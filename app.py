# -*- coding: utf-8 -*-
"""
考研备考助手（408 + 数学一/二）—— 本地 Web 应用后端
运行: python app.py   然后浏览器访问 http://127.0.0.1:8408
数据全部保存在本目录 data/ 文件夹下, 不联网上传。
"""
import functools
import io
import json
import os
import re
import threading
import time
import uuid
import webbrowser
import zipfile

from flask import Flask, jsonify, request, send_file, send_from_directory

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, 'data')
UPLOAD_DIR = os.path.join(DATA_DIR, 'uploads')
IMG_DIR = os.path.join(DATA_DIR, 'images')
DATA_FILE = os.path.join(DATA_DIR, 'data.json')
SEED_DIR = os.path.join(BASE, 'seed')
PORT = int(os.environ.get('PORT408', '8408'))

app = Flask(__name__, static_folder='static', static_url_path='/static')
app.config['MAX_CONTENT_LENGTH'] = 200 * 1024 * 1024  # 200MB 上传上限
# 可重入锁: load_data/save_data 各自加锁, 写接口再整体加锁保证 读-改-写 原子
_lock = threading.RLock()


def locked(fn):
    """让整个 load->修改->save 处于同一把锁内, 避免并发请求互相覆盖。"""
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        with _lock:
            return fn(*a, **kw)
    return wrapper

# ---------------------------------------------------------------- 数据层

def default_data():
    return {
        'version': 3,
        'settings': {'examDate': '2026-12-19', 'round': 1, 'name': '', 'exam': '408'},
        # progress[round][topicId] = 完成时间戳(秒)
        'progress': {'1': {}, '2': {}, '3': {}},
        'weak': {},          # topicId -> 1
        'records': {},       # qid -> {attempts, correct, wrong(bool 在错题本), fav, last, lastAnswer}
        'questions': [],
        # 真题逐题登分: exams[examId][year][题号] = {st(0未做/1对/2错), sc(解答题得分), ch(章节), qid(挂接题面)}
        'exams': {},
        # 已播种内置题的科目(持久记录, 避免用户删掉的内置题被重新塞回来)
        'seededSubjs': [],
    }


def upgrade_data(data):
    """旧版本 data.json 兼容: 补齐新增字段。"""
    if 'exams' not in data:
        data['exams'] = {}
    data.setdefault('settings', {}).setdefault('exam', '408')
    return data


def seed_questions():
    qs = []
    for fn in sorted(os.listdir(SEED_DIR)):
        if not fn.endswith('.json'):
            continue
        with open(os.path.join(SEED_DIR, fn), 'r', encoding='utf-8') as f:
            arr = json.load(f)
        for i, q in enumerate(arr, 1):
            q['id'] = 'b-%s-%02d' % (q['subj'], i)
            q['src'] = q.get('src') or '内置题 · 高频考点原创'
            q['builtin'] = True
            q['created'] = int(time.time())
            qs.append(q)
    return qs


def load_data():
    with _lock:
        with open(DATA_FILE, 'r', encoding='utf-8') as f:
            return upgrade_data(json.load(f))


def save_data(data):
    with _lock:
        tmp = DATA_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, DATA_FILE)


@locked
def init_data():
    for d in (DATA_DIR, UPLOAD_DIR, IMG_DIR):
        os.makedirs(d, exist_ok=True)
    if not os.path.exists(DATA_FILE):
        data = default_data()
        data['questions'] = seed_questions()
        data['seededSubjs'] = sorted(set(q['subj'] for q in data['questions']))
        save_data(data)
        return
    # 老数据升级: 补齐新科目(如数学二)的内置题, 不动用户已有内容。
    # 用持久化的 seededSubjs 判断, 这样用户删掉的内置题不会被重新塞回来。
    data = load_data()
    changed = data.get('version', 1) < 3
    seeded = data.get('seededSubjs')
    if not seeded:   # 老库首次升级: 用现存的内置题科目初始化
        seeded = sorted(set(q.get('subj') for q in data['questions'] if q.get('builtin')))
        changed = True
    seeded = set(seeded)
    for q in seed_questions():
        if q['subj'] not in seeded:
            data['questions'].append(q)
            seeded.add(q['subj'])
            changed = True
    if changed:
        data['version'] = 3
        data['seededSubjs'] = sorted(seeded)
        save_data(data)


# ---------------------------------------------------------------- PDF 引擎(多后端兼容)
# 优先 PyMuPDF(fitz); 未安装则用 pypdfium2。二者都支持文本提取与页面渲染。

_PDF_ENGINE = None


def pdf_engine():
    global _PDF_ENGINE
    if _PDF_ENGINE is None:
        try:
            import fitz  # noqa: F401
            _PDF_ENGINE = 'fitz'
        except ImportError:
            try:
                import pypdfium2  # noqa: F401
                _PDF_ENGINE = 'pdfium'
            except ImportError:
                _PDF_ENGINE = 'none'
    return _PDF_ENGINE


def pdf_scan(path):
    """返回 [{'page':1,'chars':N}, ...]"""
    eng = pdf_engine()
    out = []
    if eng == 'fitz':
        import fitz
        doc = fitz.open(path)
        for i in range(doc.page_count):
            try:
                t = doc[i].get_text('text') or ''
            except Exception:
                t = ''
            out.append({'page': i + 1, 'chars': len(t.strip())})
        doc.close()
    elif eng == 'pdfium':
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(path)
        for i in range(len(doc)):
            try:
                t = doc[i].get_textpage().get_text_bounded() or ''
            except Exception:
                t = ''
            out.append({'page': i + 1, 'chars': len(t.strip())})
        doc.close()
    else:
        raise RuntimeError('未安装 PDF 组件, 请执行: pip install pypdfium2 (或 PyMuPDF)')
    return out


def pdf_text(path, page):
    eng = pdf_engine()
    if eng == 'fitz':
        import fitz
        doc = fitz.open(path)
        if page < 1 or page > doc.page_count:
            doc.close()
            raise IndexError('页码越界')
        t = doc[page - 1].get_text('text') or ''
        doc.close()
        return t
    if eng == 'pdfium':
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(path)
        if page < 1 or page > len(doc):
            doc.close()
            raise IndexError('页码越界')
        t = doc[page - 1].get_textpage().get_text_bounded() or ''
        doc.close()
        return t
    raise RuntimeError('未安装 PDF 组件')


def pdf_png(path, page, zoom=2.0):
    eng = pdf_engine()
    if eng == 'fitz':
        import fitz
        doc = fitz.open(path)
        if page < 1 or page > doc.page_count:
            doc.close()
            raise IndexError('页码越界')
        pix = doc[page - 1].get_pixmap(matrix=fitz.Matrix(zoom, zoom))
        png = pix.tobytes('png')
        doc.close()
        return png
    if eng == 'pdfium':
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(path)
        if page < 1 or page > len(doc):
            doc.close()
            raise IndexError('页码越界')
        pil = doc[page - 1].render(scale=zoom).to_pil()
        doc.close()
        buf = io.BytesIO()
        pil.save(buf, format='PNG')
        return buf.getvalue()
    raise RuntimeError('未安装 PDF 组件')


# ---------------------------------------------------------------- 页面

@app.route('/')
def index():
    return send_from_directory(os.path.join(BASE, 'static'), 'index.html')


@app.route('/images/<path:name>')
def image(name):
    return send_from_directory(IMG_DIR, name)


# ---------------------------------------------------------------- 状态 / 进度

@app.route('/api/state')
def api_state():
    return jsonify(load_data())


@app.route('/api/settings', methods=['POST'])
@locked
def api_settings():
    body = request.get_json(force=True)
    data = load_data()
    for k in ('examDate', 'round', 'name', 'exam'):
        if k in body:
            data['settings'][k] = body[k]
    save_data(data)
    return jsonify({'ok': True, 'settings': data['settings']})


@app.route('/api/progress', methods=['POST'])
@locked
def api_progress():
    body = request.get_json(force=True)
    rnd = str(body.get('round', 1))
    tid = body.get('topicId')
    done = bool(body.get('done'))
    data = load_data()
    if rnd not in data['progress']:
        data['progress'][rnd] = {}
    if done:
        data['progress'][rnd][tid] = int(time.time())
    else:
        data['progress'][rnd].pop(tid, None)
    save_data(data)
    return jsonify({'ok': True})


@app.route('/api/progress/batch', methods=['POST'])
@locked
def api_progress_batch():
    """整章勾选/取消: {round, topicIds:[], done}"""
    body = request.get_json(force=True)
    rnd = str(body.get('round', 1))
    done = bool(body.get('done'))
    now = int(time.time())
    data = load_data()
    bucket = data['progress'].setdefault(rnd, {})
    for tid in body.get('topicIds', []):
        if done:
            bucket[tid] = now
        else:
            bucket.pop(tid, None)
    save_data(data)
    return jsonify({'ok': True})


@app.route('/api/weak', methods=['POST'])
@locked
def api_weak():
    body = request.get_json(force=True)
    tid = body.get('topicId')
    data = load_data()
    if body.get('weak'):
        data['weak'][tid] = 1
    else:
        data['weak'].pop(tid, None)
    save_data(data)
    return jsonify({'ok': True})


# ---------------------------------------------------------------- 做题记录

def _blank_rec():
    # mastery: 0 未做 / 1 完全不会 / 2 不熟练 / 3 已掌握
    return {'attempts': 0, 'correct': 0, 'wrong': False, 'fav': False,
            'mastery': 0, 'note': ''}


@app.route('/api/record', methods=['POST'])
@locked
def api_record():
    """{qid, correct: bool, answer: str, mastery?: 1/2/3}
    mastery 是借鉴在线题库的三档自评（完全不会/不熟练/已掌握），
    数学主观题按档次记比单纯对错更准；未传时按 correct 推断。"""
    body = request.get_json(force=True)
    qid = body.get('qid')
    correct = bool(body.get('correct'))
    m = body.get('mastery')
    if isinstance(m, bool) or m not in (1, 2, 3):
        m = 3 if correct else 1
    data = load_data()
    r = data['records'].setdefault(qid, _blank_rec())
    r['attempts'] = int(r.get('attempts') or 0) + 1
    if correct:
        r['correct'] = int(r.get('correct') or 0) + 1
    r['mastery'] = m
    r['wrong'] = m < 3              # 未掌握(完全不会/不熟练)留在错题本
    r['last'] = int(time.time())
    r['lastAnswer'] = body.get('answer', '')
    save_data(data)
    return jsonify({'ok': True, 'record': r})


@app.route('/api/note', methods=['POST'])
@locked
def api_note():
    """{qid, note} 题目笔记（借鉴在线题库的笔记功能）"""
    body = request.get_json(force=True)
    qid = body.get('qid')
    note = body.get('note')
    if not isinstance(note, str):
        return jsonify({'ok': False, 'error': 'note 应为字符串'}), 400
    data = load_data()
    if not any(q['id'] == qid for q in data['questions']):
        return jsonify({'ok': False, 'error': '题目不存在'}), 404
    r = data['records'].setdefault(qid, _blank_rec())
    r['note'] = note[:4000]
    save_data(data)
    return jsonify({'ok': True})


@app.route('/api/fav', methods=['POST'])
@locked
def api_fav():
    body = request.get_json(force=True)
    qid = body.get('qid')
    data = load_data()
    r = data['records'].setdefault(qid, _blank_rec())
    r['fav'] = bool(body.get('fav'))
    save_data(data)
    return jsonify({'ok': True})


@app.route('/api/wrong/remove', methods=['POST'])
@locked
def api_wrong_remove():
    body = request.get_json(force=True)
    data = load_data()
    r = data['records'].get(body.get('qid'))
    if r:
        r['wrong'] = False
        save_data(data)
    return jsonify({'ok': True})


# ---------------------------------------------------------------- 真题逐题登分

@app.route('/api/exam/slot', methods=['POST'])
@locked
def api_exam_slot():
    """{exam, year, n, st?, sc?, ch?, qid?} -> 更新一格登分记录"""
    body = request.get_json(force=True)
    exam = str(body.get('exam') or '')
    year = str(body.get('year') or '')
    n = str(body.get('n') or '')
    if not exam or not year or not n:
        return jsonify({'ok': False, 'error': '参数不完整'}), 400
    if not exam.isascii() or len(exam) > 20 or not year.isdigit() or not n.isdigit():
        return jsonify({'ok': False, 'error': '参数格式不正确'}), 400
    # 逐键校验后再落库, 避免脏数据写进 data.json
    patch = {}
    if 'st' in body:
        st = body['st']
        if isinstance(st, bool) or st not in (0, 1, 2):
            return jsonify({'ok': False, 'error': 'st 取值非法(应为 0/1/2)'}), 400
        patch['st'] = int(st)
    if 'sc' in body:
        sc = body['sc']
        if sc is None or sc == '':
            patch['sc'] = None
        elif isinstance(sc, bool) or not isinstance(sc, (int, float)):
            return jsonify({'ok': False, 'error': 'sc 应为数字或 null'}), 400
        else:
            patch['sc'] = max(0, min(150, round(float(sc), 1)))
    if 'ch' in body:
        ch = body['ch']
        if ch is None:
            ch = ''
        if not isinstance(ch, str) or len(ch) > 40:
            return jsonify({'ok': False, 'error': 'ch 格式不正确'}), 400
        patch['ch'] = ch
    if 'qid' in body:
        qid = body['qid']
        if qid is not None and (not isinstance(qid, str) or len(qid) > 60):
            return jsonify({'ok': False, 'error': 'qid 格式不正确'}), 400
        patch['qid'] = qid
    data = load_data()
    slot = (data['exams'].setdefault(exam, {})
            .setdefault(year, {})
            .setdefault(n, {'st': 0, 'sc': None, 'ch': '', 'qid': None}))
    slot.update(patch)
    save_data(data)
    return jsonify({'ok': True, 'slot': slot})


# ---------------------------------------------------------------- 题库 CRUD

def _clean_question(q):
    qtype = q.get('type', 'single')
    if qtype not in ('single', 'fill', 'comp'):
        qtype = 'single'
    out = {
        'type': qtype,
        'subj': q.get('subj', 'ds'),
        'ch': q.get('ch', ''),
        'stem': (q.get('stem') or '').strip(),
        'opts': [str(o).strip() for o in (q.get('opts') or [])],
        'ans': (q.get('ans') or '').strip().upper(),
        'ansText': (q.get('ansText') or '').strip(),
        'expl': (q.get('expl') or '').strip(),
        'src': (q.get('src') or '导入').strip(),
        'diff': int(q.get('diff') or 2),
        'img': q.get('img') or '',
        'ansImg': q.get('ansImg') or '',                  # 答案/解析附图
        'tags': str(q.get('tags') or '').strip()[:200],   # 细分考点标签
        'core': bool(q.get('core')),                      # 核心/必做题
    }
    if out['type'] == 'single' and out['ans'] not in ('A', 'B', 'C', 'D'):
        out['ans'] = ''
    return out


@app.route('/api/questions', methods=['POST'])
@locked
def api_questions_add():
    """单题 {question:{...}} 或批量 {batch:[{...},...]}"""
    body = request.get_json(force=True)
    items = body.get('batch') or ([body['question']] if body.get('question') else [])
    data = load_data()
    added = []
    for q in items:
        cq = _clean_question(q)
        if not cq['stem']:
            continue
        cq['id'] = 'u-' + uuid.uuid4().hex[:10]
        cq['builtin'] = False
        cq['created'] = int(time.time())
        data['questions'].append(cq)
        added.append(cq['id'])
    save_data(data)
    return jsonify({'ok': True, 'added': added, 'count': len(added)})


@app.route('/api/questions/<qid>', methods=['PUT', 'DELETE'])
@locked
def api_questions_edit(qid):
    data = load_data()
    idx = next((i for i, q in enumerate(data['questions']) if q['id'] == qid), -1)
    if idx < 0:
        return jsonify({'ok': False, 'error': '题目不存在'}), 404
    if request.method == 'DELETE':
        old = data['questions'].pop(idx)
        for key in ('img', 'ansImg'):
            img = old.get(key)
            if not img:
                continue
            p = os.path.join(IMG_DIR, os.path.basename(img))
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        data['records'].pop(qid, None)
    else:
        body = request.get_json(force=True)
        cq = _clean_question(body)
        keep = data['questions'][idx]
        cq['id'] = qid
        cq['builtin'] = keep.get('builtin', False)
        cq['created'] = keep.get('created')
        # 保留来源标识, 避免编辑过的题在重新导入数据包时又进来一份
        for k in ('packId', 'migId'):
            if keep.get(k) is not None:
                cq[k] = keep[k]
        if not cq['tags'] and keep.get('tags'):
            cq['tags'] = keep['tags']
        if not cq['img']:
            cq['img'] = keep.get('img', '')
        if not cq['ansImg']:
            cq['ansImg'] = keep.get('ansImg', '')
        data['questions'][idx] = cq
    save_data(data)
    return jsonify({'ok': True})


@app.route('/api/questions/<qid>/image', methods=['POST'])
@locked
def api_question_image(qid):
    """接收 dataURL 或上传文件, 保存为题目附图"""
    data = load_data()
    q = next((x for x in data['questions'] if x['id'] == qid), None)
    if not q:
        return jsonify({'ok': False, 'error': '题目不存在'}), 404
    raw, ext = None, 'png'
    if 'file' in request.files:
        f = request.files['file']
        raw = f.read()
        ext = (f.filename.rsplit('.', 1)[-1] or 'png').lower()
    else:
        body = request.get_json(force=True)
        durl = body.get('dataUrl', '')
        m = re.match(r'data:image/(\w+);base64,(.+)', durl, re.S)
        if m:
            import base64
            ext = m.group(1)
            raw = base64.b64decode(m.group(2))
    if not raw:
        return jsonify({'ok': False, 'error': '未收到图片'}), 400
    if ext not in ('png', 'jpg', 'jpeg', 'gif', 'webp'):
        ext = 'png'
    name = qid + '-' + uuid.uuid4().hex[:6] + '.' + ext
    with open(os.path.join(IMG_DIR, name), 'wb') as f:
        f.write(raw)
    q['img'] = name
    save_data(data)
    return jsonify({'ok': True, 'img': name})


# ---------------------------------------------------------------- PDF 导入

def _doc_path(doc_id):
    doc_id = os.path.basename(doc_id)
    return os.path.join(UPLOAD_DIR, doc_id + '.pdf')


@app.route('/api/import/upload', methods=['POST'])
def api_import_upload():
    if 'file' not in request.files:
        return jsonify({'ok': False, 'error': '未收到文件'}), 400
    if pdf_engine() == 'none':
        return jsonify({'ok': False, 'error': '未安装 PDF 组件, 请执行: pip install pypdfium2'}), 500
    f = request.files['file']
    doc_id = 'doc' + uuid.uuid4().hex[:10]
    path = _doc_path(doc_id)
    f.save(path)
    try:
        pages = pdf_scan(path)
    except Exception as e:
        try:
            os.remove(path)
        except OSError:
            pass
        return jsonify({'ok': False, 'error': 'PDF 打开失败: %s' % e}), 400
    return jsonify({'ok': True, 'docId': doc_id, 'pageCount': len(pages),
                    'pages': pages, 'name': f.filename, 'engine': pdf_engine()})


@app.route('/api/import/text')
def api_import_text():
    doc_id = request.args.get('doc', '')
    page = int(request.args.get('page', '1'))
    path = _doc_path(doc_id)
    if not os.path.exists(path):
        return jsonify({'ok': False, 'error': '文档不存在'}), 404
    try:
        txt = pdf_text(path, page)
    except IndexError:
        return jsonify({'ok': False, 'error': '页码越界'}), 400
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500
    return jsonify({'ok': True, 'text': txt})


# ---- OCR 引擎(多后端兼容): RapidOCR(推荐, 中文效果好) -> pytesseract(备选)
_OCR = {'kind': None, 'engine': None, 'err': None}
_ocr_lock = threading.Lock()


def get_ocr():
    with _ocr_lock:
        if _OCR['kind'] is not None or _OCR['err'] is not None:
            return _OCR
        try:
            try:
                from rapidocr_onnxruntime import RapidOCR   # 旧包名
            except ImportError:
                from rapidocr import RapidOCR               # 新包名
            _OCR['engine'] = RapidOCR()
            _OCR['kind'] = 'rapid'
            return _OCR
        except Exception:
            pass
        try:
            import pytesseract
            from PIL import Image  # noqa: F401
            pytesseract.get_tesseract_version()
            langs = []
            try:
                langs = pytesseract.get_languages(config='')
            except Exception:
                pass
            lang = 'chi_sim+eng' if 'chi_sim' in langs else 'eng'
            _OCR['engine'] = (pytesseract, lang)
            _OCR['kind'] = 'tesseract'
            return _OCR
        except Exception as e:
            _OCR['err'] = ('未找到可用的 OCR 引擎。推荐执行: pip install rapidocr-onnxruntime '
                           '(安装后重启软件)。原始信息: %s' % e)
            return _OCR


def ocr_png_bytes(png):
    st = get_ocr()
    if st['kind'] == 'rapid':
        res = st['engine'](png)
        # 兼容两代返回格式: (list,elapse) 或 RapidOCROutput 对象
        if isinstance(res, tuple):
            items = res[0] or []
            lines = [it[1] for it in items]
        else:
            lines = list(getattr(res, 'txts', None) or [])
        return '\n'.join(lines)
    if st['kind'] == 'tesseract':
        import io as _io
        from PIL import Image
        pytesseract, lang = st['engine']
        img = Image.open(_io.BytesIO(png))
        return pytesseract.image_to_string(img, lang=lang)
    raise RuntimeError(st['err'] or 'OCR 不可用')


@app.route('/api/ocr/status')
def api_ocr_status():
    st = get_ocr()
    if st['kind']:
        return jsonify({'available': True, 'engine': st['kind']})
    return jsonify({'available': False,
                    'hint': '扫描版识别需要 OCR 引擎, 请执行: pip install rapidocr-onnxruntime 后重启软件。'})


@app.route('/api/import/ocr')
def api_import_ocr():
    doc_id = request.args.get('doc', '')
    page = int(request.args.get('page', '1'))
    path = _doc_path(doc_id)
    if not os.path.exists(path):
        return jsonify({'ok': False, 'error': '文档不存在'}), 404
    st = get_ocr()
    if not st['kind']:
        return jsonify({'ok': False, 'error': st['err'] or 'OCR 不可用'}), 500
    try:
        png = pdf_png(path, page, zoom=2.0)
        text = ocr_png_bytes(png)
    except IndexError:
        return jsonify({'ok': False, 'error': '页码越界'}), 400
    except Exception as e:
        return jsonify({'ok': False, 'error': 'OCR 失败: %s' % e}), 500
    return jsonify({'ok': True, 'text': text, 'engine': st['kind']})


@app.route('/api/ocr/image', methods=['POST'])
def api_ocr_image():
    """对前端框选截图(dataURL)做本地 OCR, 返回识别文字"""
    body = request.get_json(force=True)
    m = re.match(r'data:image/(\w+);base64,(.+)', body.get('dataUrl', ''), re.S)
    if not m:
        return jsonify({'ok': False, 'error': '未收到图片'}), 400
    st = get_ocr()
    if not st['kind']:
        return jsonify({'ok': False, 'error': st['err'] or 'OCR 不可用'}), 500
    import base64
    try:
        raw = base64.b64decode(m.group(2))
        text = ocr_png_bytes(raw)
    except Exception as e:
        return jsonify({'ok': False, 'error': 'OCR 失败: %s' % e}), 500
    return jsonify({'ok': True, 'text': text, 'engine': st['kind']})


@app.route('/api/import/pageimg')
def api_import_pageimg():
    doc_id = request.args.get('doc', '')
    page = int(request.args.get('page', '1'))
    zoom = float(request.args.get('zoom', '1.5'))
    path = _doc_path(doc_id)
    if not os.path.exists(path):
        return jsonify({'ok': False, 'error': '文档不存在'}), 404
    try:
        png = pdf_png(path, page, zoom=zoom)
    except IndexError:
        return jsonify({'ok': False, 'error': '页码越界'}), 400
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500
    return send_file(io.BytesIO(png), mimetype='image/png')


# ---------------------------------------------------------------- 旧版数学二(单文件 HTML)备份迁移

def _map_math_id(old):
    """旧版数学二知识点/章节 id 映射: g3-2 -> gs3-2, x1 -> xd1"""
    old = str(old or '')
    if old.startswith('g'):
        return 'gs' + old[1:]
    if old.startswith('x'):
        return 'xd' + old[1:]
    return old


@app.route('/api/import-mathbak', methods=['POST'])
@locked
def api_import_mathbak():
    """导入《考研数学二进度管理.html》导出的 JSON 备份(app: ky2-tracker),
    迁移知识点进度/题库(含图片题)/做题记录/真题登分, 追加合并, 不覆盖现有数据。"""
    if 'file' not in request.files:
        return jsonify({'ok': False, 'error': '未收到文件'}), 400
    try:
        bak = json.loads(request.files['file'].read().decode('utf-8'))
    except Exception:
        return jsonify({'ok': False, 'error': '文件不是有效的 JSON'}), 400
    if not isinstance(bak, dict):
        return jsonify({'ok': False, 'error': '备份内容格式不正确'}), 400
    if bak.get('app') != 'ky2-tracker':
        return jsonify({'ok': False, 'error': '不是旧版数学二软件的备份文件（应为其「导出全部数据」生成的 JSON）'}), 400
    # 各段类型校验: 缺失(None)可以, 类型不对说明文件损坏
    for key, typ, label in (('questions', list, '题库'), ('progress', dict, '进度'), ('exams', dict, '真题记录')):
        v = bak.get(key)
        if v is not None and not isinstance(v, typ):
            return jsonify({'ok': False, 'error': '备份文件的「%s」部分格式不正确' % label}), 400
    import base64
    data = load_data()
    now = int(time.time())
    written = []          # 已写盘的图片, 出错时回滚删除
    n_topics = n_q = n_slots = n_dup = 0
    try:
        # 1) 知识点进度: 旧版"已完成(2)"记入当前轮次; "在学(1)"不算完成, 不迁移
        bucket = data['progress'].setdefault(str(data['settings'].get('round', 1)), {})
        for kpid, stv in (bak.get('progress') or {}).items():
            if stv == 2:
                tid = _map_math_id(kpid)
                if tid not in bucket:
                    bucket[tid] = now
                    n_topics += 1
        # 2) 题库(文字题/图片题) + 做题记录。用 migId 记住旧 id, 重复导入同一备份不再复制
        done = {q.get('migId'): q['id'] for q in data['questions'] if q.get('migId') is not None}
        idmap = {}
        for oq in (bak.get('questions') or []):
            if not isinstance(oq, dict):
                continue
            oid = oq.get('id')
            if oid is not None and oid in done:
                idmap[oid] = done[oid]     # 指向首次导入的题, 保持真题挂接一致
                n_dup += 1
                continue
            ch = _map_math_id(oq.get('chapter') or '')
            stem = str(oq.get('text') or '').strip()
            img_name = ''
            m = re.match(r'data:image/(\w+);base64,(.+)', str(oq.get('imgB64') or ''), re.S)
            if m:
                ext = m.group(1).lower()
                if ext not in ('png', 'jpg', 'jpeg', 'gif', 'webp'):
                    ext = 'png'
                raw = base64.b64decode(m.group(2))     # 先解码, 失败不留空文件
                img_name = 'mig-' + uuid.uuid4().hex[:10] + '.' + ext
                with open(os.path.join(IMG_DIR, img_name), 'wb') as f:
                    f.write(raw)
                written.append(img_name)
            if not stem and not img_name:
                continue
            nq = {
                'id': 'u-' + uuid.uuid4().hex[:10],
                'type': 'comp',
                'subj': 'xd' if ch.startswith('xd') else 'gs',
                'ch': ch,
                'stem': stem or '（图片题，题面见附图）',
                'opts': [], 'ans': '', 'ansText': '',
                'expl': str(oq.get('note') or '').strip(),
                'src': str(oq.get('source') or '旧版数学二导入').strip(),
                'diff': 2, 'img': img_name,
                'builtin': False, 'created': now,
                'migId': oid,
            }
            data['questions'].append(nq)
            n_q += 1
            if oid is not None:
                idmap[oid] = nq['id']
                done[oid] = nq['id']
            attempts = int(oq.get('attempts') or 0)
            wrongs = int(oq.get('wrongs') or 0)
            if attempts > 0 or oq.get('inWrongBook'):
                data['records'][nq['id']] = {
                    'attempts': attempts, 'correct': max(0, attempts - wrongs),
                    'wrong': bool(oq.get('inWrongBook')), 'fav': False, 'last': now,
                }
        # 3) 真题逐题登分(含挂接题面的 id 换算)
        ex = data['exams'].setdefault('math2', {})
        for year, slots in (bak.get('exams') or {}).items():
            if not str(year).isdigit():
                continue
            tgt = ex.setdefault(str(year), {})
            for n, s in (slots or {}).items():
                if not isinstance(s, dict) or str(n) in tgt:
                    continue   # 本机已有记录的题不覆盖
                st = s.get('st')
                tgt[str(n)] = {
                    'st': st if st in (0, 1, 2) else 0,
                    'sc': s.get('sc') if isinstance(s.get('sc'), (int, float)) and not isinstance(s.get('sc'), bool) else None,
                    'ch': _map_math_id(s.get('ch') or ''),
                    'qid': idmap.get(s.get('qid')),
                }
                n_slots += 1
    except Exception as e:
        for fn in written:
            try:
                os.remove(os.path.join(IMG_DIR, fn))
            except OSError:
                pass
        return jsonify({'ok': False, 'error': '备份内容格式不正确: %s' % e}), 400
    save_data(data)
    return jsonify({'ok': True, 'topics': n_topics, 'questions': n_q,
                    'slots': n_slots, 'skipped': n_dup})


# ---------------------------------------------------------------- 题库数据包导入
# 由题库提供方导出 JSON 数据包, 在本软件一键导入。格式说明见 docs/题库数据包格式.md。
# 兼容多种常见形态: 本软件原生包 / 分类树+题目 / 接口响应数组 / 纯题目数组。

PACK_ATTR_DEFAULT = '题库数据包'

# 提供方章节名 -> 本软件章节。值为 None 表示该考试不考, 整题跳过。
# 408 四科为共用条目(数据包若含 408 内容也能落位)。
_PACK_ALIAS_408 = {
    '数据结构': 'ds1', '计算机组成原理': 'co1', '操作系统': 'os1', '计算机网络': 'net1',
}
# 数学二: 不考 级数 / 概率统计 / 空间解析几何 / 三重积分与曲线曲面积分 / 数一专项
_PACK_ALIAS_M2 = {
    '极限': 'gs1', '函数极限连续': 'gs1', '函数、极限、连续': 'gs1', '函数': 'gs1', '连续': 'gs1',
    '一元微分': 'gs2', '一元函数微分学': 'gs2', '导数与微分': 'gs2', '微分学': 'gs2',
    '一元积分': 'gs3', '一元函数积分学': 'gs3', '积分学': 'gs3', '定积分': 'gs3', '不定积分': 'gs3',
    '多元微分': 'gs4', '多元函数微积分学': 'gs4', '多元函数微分学': 'gs4',
    '二重积分': 'gs4', '重积分': 'gs4',
    '微分方程': 'gs5', '常微分方程': 'gs5',
    '行列式': 'xd1', '矩阵': 'xd2', '向量': 'xd3', '向量组': 'xd3',
    '线性方程组': 'xd4', '方程组': 'xd4',
    '特征值与特征向量': 'xd5', '特征值和特征向量': 'xd5', '特征值': 'xd5', '相似对角化': 'xd5',
    '二次型': 'xd6',
    # 数二不考
    '级数': None, '无穷级数': None, '幂级数': None, '傅里叶级数': None,
    '向量代数与空间解析几何': None, '空间解析几何': None, '向量代数': None,
    '三重积分': None, '曲线积分': None, '曲面积分': None, '多元函数积分学': None,
    '格林公式': None, '高斯公式': None, '斯托克斯公式': None, '场论': None,
    '方向导数与梯度': None,
    '概率统计': None, '概率论与数理统计': None, '概率论': None,
    '数学一专项': None, '数一专项': None,
}
# 数学一: 高数 8 章 + 线代 6 章 + 概率统计 8 章
_PACK_ALIAS_M1 = {
    '极限': 'm1g1', '函数极限连续': 'm1g1', '函数、极限、连续': 'm1g1', '函数': 'm1g1', '连续': 'm1g1',
    '一元微分': 'm1g2', '一元函数微分学': 'm1g2', '导数与微分': 'm1g2', '微分学': 'm1g2',
    '一元积分': 'm1g3', '一元函数积分学': 'm1g3', '积分学': 'm1g3', '定积分': 'm1g3', '不定积分': 'm1g3',
    '向量代数与空间解析几何': 'm1g4', '空间解析几何': 'm1g4', '向量代数': 'm1g4', '空间几何': 'm1g4',
    '多元微分': 'm1g5', '多元函数微分学': 'm1g5', '偏导数与全微分': 'm1g5',
    '方向导数与梯度': 'm1g5', '多元函数微积分学': 'm1g5',
    '多元函数积分学': 'm1g6', '二重积分': 'm1g6', '三重积分': 'm1g6', '重积分': 'm1g6',
    '曲线积分': 'm1g6', '曲面积分': 'm1g6', '线面积分': 'm1g6',
    '格林公式': 'm1g6', '高斯公式': 'm1g6', '斯托克斯公式': 'm1g6', '场论': 'm1g6',
    '级数': 'm1g7', '无穷级数': 'm1g7', '幂级数': 'm1g7', '傅里叶级数': 'm1g7', '常数项级数': 'm1g7',
    '微分方程': 'm1g8', '常微分方程': 'm1g8',
    '行列式': 'm1x1', '矩阵': 'm1x2', '向量': 'm1x3', '向量组': 'm1x3',
    '线性方程组': 'm1x4', '方程组': 'm1x4',
    '特征值与特征向量': 'm1x5', '特征值和特征向量': 'm1x5', '特征值': 'm1x5', '相似对角化': 'm1x5',
    '二次型': 'm1x6',
    '随机事件和概率': 'm1p1', '随机事件与概率': 'm1p1', '事件与概率': 'm1p1', '概率论基础': 'm1p1',
    '随机变量及其分布': 'm1p2', '一维随机变量': 'm1p2', '随机变量': 'm1p2',
    '多维随机变量及其分布': 'm1p3', '二维随机变量': 'm1p3', '多维随机变量': 'm1p3',
    '随机变量的数字特征': 'm1p4', '数字特征': 'm1p4', '期望与方差': 'm1p4',
    '大数定律和中心极限定理': 'm1p5', '大数定律中心极限定理': 'm1p5',
    '大数定律': 'm1p5', '中心极限定理': 'm1p5',
    '数理统计的基本概念': 'm1p6', '统计初步': 'm1p6', '数理统计': 'm1p6', '抽样分布': 'm1p6',
    '参数估计': 'm1p7', '点估计': 'm1p7', '区间估计': 'm1p7',
    '假设检验': 'm1p8',
    '数学一专项': 'm1x3', '数一专项': 'm1x3',
}
PACK_ALIAS = {'math1': _PACK_ALIAS_M1, 'math2': _PACK_ALIAS_M2, '408': _PACK_ALIAS_408}
# 各考试的默认落位章节(匹配不上时用), 以及卷面题号->题型的映射适用范围
PACK_MATH_EXAMS = ('math1', 'math2')


# 章节 id 前缀 -> 科目 id。按前缀长度从长到短匹配, 避免 'm1x' 被 'm1' 之类截断。
PACK_SUBJ_PREFIX = ('m1g', 'm1x', 'm1p', 'net', 'gs', 'xd', 'ds', 'co', 'os')
# 各考试匹配不上章节时的兜底科目
PACK_FALLBACK_SUBJ = {'math1': 'm1g', 'math2': 'gs', '408': 'ds'}


_CH_ID_RE = re.compile(r'^(m1g|m1x|m1p|gs|xd|ds|co|os|net)([1-9]\d?)$')
# 各考试允许的章节前缀
_EXAM_PREFIX = {'math1': ('m1g', 'm1x', 'm1p'), 'math2': ('gs', 'xd'),
                '408': ('ds', 'co', 'os', 'net')}


def _pack_explicit_ch(it, exam):
    """数据包可用 chapter_id 直接指定章节（工具生成的包用得上）。
    校验格式与考试归属，不合法就返回 None 交给按名匹配。"""
    v = str(it.get('chapter_id') or it.get('chapterId') or '').strip()
    if not v:
        return None
    m = _CH_ID_RE.match(v)
    if not m:
        return None
    if m.group(1) not in _EXAM_PREFIX.get(exam, ()):
        return None                       # 章节不属于目标考试
    return v


def _pack_subj_of(ch, exam):
    """由章节 id 反查科目 id; 章节为空时用该考试的兜底科目。"""
    ch = str(ch or '')
    for p in sorted(PACK_SUBJ_PREFIX, key=len, reverse=True):
        if ch.startswith(p):
            return p
    return PACK_FALLBACK_SUBJ.get(exam, 'gs')


def _pack_norm(s):
    """归一化分类名: 去掉编号/空白/标点, 便于匹配别名表。"""
    s = str(s or '').strip()
    s = re.sub(r'^第?\s*[0-9一二三四五六七八九十]+\s*[章节、.．)）]\s*', '', s)
    s = re.sub(r'[（(].*?[)）]', '', s)
    return re.sub(r'[\s·,，、/]+', '', s)


def _pack_map_ch(path, exam):
    """按分类路径找本软件章节。返回 (ch, skip); skip=True 表示该考试不考, 应跳过。
    路径按「细 -> 粗」匹配, 这样「多元函数积分学 / 三重积分」优先命中更精确的条目。"""
    alias = PACK_ALIAS.get(exam) or {}
    names = [n for n in (path or []) if n]
    norm_alias = {}
    for k, v in alias.items():
        norm_alias[_pack_norm(k)] = v
    for n in reversed(names):            # 由细到粗精确匹配
        key = _pack_norm(n)
        if key in norm_alias:
            v = norm_alias[key]
            return (None, True) if v is None else (v, False)
    for n in reversed(names):            # 再做包含匹配
        key = _pack_norm(n)
        for ak, v in norm_alias.items():
            if ak and ak in key:
                return (None, True) if v is None else (v, False)
    return None, False


_YEAR_RE = re.compile(r'(19[89]\d|20[0-4]\d)')


def _pack_year_kind(path, source, exam):
    """从分类路径/来源里识别真题信息。
    返回 (year, other_exam): year 为目标考试的真题年份(无则 None);
    other_exam=True 表示这是别的考试(如导入数一时遇到数二/数三)的真题, 应整题跳过。"""
    joined = ' '.join([str(x) for x in (path or [])] + [str(source or '')])
    if '真题' not in joined and '历年' not in joined:
        return None, False
    want, others = ('一', ('二', '三')) if exam == 'math1' else ('二', ('一', '三'))
    if exam in PACK_MATH_EXAMS:
        is_want = bool(re.search(r'数\s*%s|数学\s*%s' % (want, want), joined))
        has_other = bool(re.search(r'数\s*[%s]|数学\s*[%s]'
                                   % (''.join(others), ''.join(others)), joined))
        if has_other and not is_want:
            return None, True      # 明确标的是另一门数学 -> 不收
    m = _YEAR_RE.search(joined)
    return (int(m.group(1)) if m else None), False


def _pack_paper_kind(year, n):
    """按数一/数二卷面结构推断题型(两者题量题型一致):
    2021+ 22题(1-10单选/11-16填空/17-22解答);
    2020 及以前 23题(1-8单选/9-14填空/15-23解答)。"""
    if year >= 2021:
        return 'single' if n <= 10 else ('fill' if n <= 16 else 'comp')
    return 'single' if n <= 8 else ('fill' if n <= 14 else 'comp')


def _pack_extract(pack):
    """把各种数据包形态统一成 [{item, path, source}]。"""
    out = []
    cat_path = {}          # 分类 id -> 路径(list)

    def walk_cats(nodes, prefix):
        for nd in (nodes or []):
            if not isinstance(nd, dict):
                continue
            name = nd.get('name') or nd.get('title') or ''
            p = prefix + [name]
            cid = nd.get('id')
            if cid is not None:
                cat_path[cid] = p
            walk_cats(nd.get('children'), p)

    def collect(obj):
        """递归找题目数组。"""
        if isinstance(obj, list):
            for x in obj:
                collect(x)
            return
        if not isinstance(obj, dict):
            return
        # 接口响应壳: {data:{items:[...]}} / {data:[...]}
        if 'data' in obj and isinstance(obj['data'], (dict, list)):
            collect(obj['data'])
        for key in ('items', 'questions', 'list', 'rows'):
            if isinstance(obj.get(key), list):
                for it in obj[key]:
                    if isinstance(it, dict):
                        out.append(it)
                return
        # 单题对象
        if obj.get('stem') or obj.get('stem_md') or obj.get('content') or obj.get('title'):
            out.append(obj)

    if isinstance(pack, dict):
        walk_cats(pack.get('categories') or pack.get('category_tree'), [])
    collect(pack)

    res = []
    for it in out:
        path = it.get('category_full_path') or it.get('category_name') or it.get('categoryPath')
        if isinstance(path, str):
            path = [p.strip() for p in re.split(r'[/>›»]', path) if p.strip()]
        elif not isinstance(path, list):
            path = None
        if not path:
            ids = it.get('category_ids') or ([it['category_id']] if it.get('category_id') is not None else [])
            best = []
            for cid in ids:
                p = cat_path.get(cid)
                if p and len(p) > len(best):
                    best = p
            path = best
        if not path and it.get('chapter'):
            path = [str(it['chapter'])]
        res.append({'item': it, 'path': path or [], 'source': it.get('source') or it.get('src') or ''})
    return res


def _pack_conv(rec, attr, exam):
    """数据包题目 -> 本软件题目。保留 Markdown/LaTeX 原文, 前端 KaTeX 渲染。
    返回 (question, year, serial) ; question 为 None 表示跳过。"""
    it = rec['item']
    stem = str(it.get('stem') or it.get('stem_md') or it.get('content') or it.get('title') or '').strip()
    stem_img_b64 = it.get('stemImgB64') or it.get('imgB64') or ''
    if not stem and not stem_img_b64:
        return None, None, None       # 既无题干文字也无题面图
    explicit = _pack_explicit_ch(it, exam)
    if explicit:
        ch, skip = explicit, False
    else:
        ch, skip = _pack_map_ch(rec['path'], exam)
    src_text = str(rec['source'] or '').strip()
    year, other_exam = _pack_year_kind(rec['path'], src_text, exam)
    sn = it.get('serial_number')
    sn = int(sn) if isinstance(sn, int) or (isinstance(sn, str) and str(sn).isdigit()) else None
    if other_exam:
        return None, None, None          # 是另一门考试的真题
    if skip and not year:
        return None, None, None          # 目标考试不考的章节内容
    if not ch:
        ch = ''                          # 归到「未指定章节」, 用户可在题库里改

    # 题型
    qt = str(it.get('question_type') or it.get('type') or '').lower()
    if year and sn and exam in PACK_MATH_EXAMS:
        kind = _pack_paper_kind(year, sn)
    elif qt in ('single', 'single_choice', 'choice', 'radio'):
        kind = 'single'
    elif qt in ('fill', 'blank', 'fill_blank'):
        kind = 'fill'
    elif qt in ('comp', 'subjective', 'essay', 'solve'):
        kind = 'comp' if not re.search(r'\\underline|\\hspace\s*\{', stem) else 'fill'
    elif re.search(r'\\underline|\\hspace\s*\{|填\s*空', stem):
        kind = 'fill'
    else:
        kind = 'single' if (it.get('options') or it.get('option_a')) else 'comp'

    # 选项与答案
    opts, ans = [], ''
    raw_opts = it.get('options') or it.get('opts')
    if isinstance(raw_opts, list) and raw_opts:
        for o in raw_opts[:4]:
            if isinstance(o, dict):
                opts.append(str(o.get('content_md') or o.get('content') or o.get('text') or '').strip())
            else:
                opts.append(str(o).strip())
    else:
        for k in ('a', 'b', 'c', 'd'):
            v = it.get('option_' + k)
            if v is not None:
                opts.append(str(v).strip())
    ca = it.get('correct_answer')
    if ca is None:
        ca = it.get('ans')
    ca = str(ca or '').strip()
    # 有的包把答案放在 answer.option_ids: ["opt-b"]
    a = it.get('answer')
    if isinstance(a, dict) and not ca:
        oid = (a.get('option_ids') or [None])[0]
        m = re.search(r'([a-dA-D])\s*$', str(oid or ''))
        if m:
            ca = m.group(1)
    if len(ca) == 1 and ca.upper() in 'ABCD':
        ans = ca.upper()
    if kind == 'single':
        while len(opts) < 4:
            opts.append('')
        if not ans and not any(opts):
            kind = 'comp'                # 既没答案也没选项, 当主观题处理

    # 参考答案 / 解析
    ansText = ''
    if isinstance(a, dict):
        ansText = str(a.get('reference_answer_md') or a.get('reference_answer') or a.get('text') or '').strip()
    elif isinstance(a, str):
        ansText = a.strip()
    if not ansText:
        ansText = str(it.get('ansText') or it.get('reference_answer_md') or '').strip()
    if not ansText and ca and ca.upper() not in ('A', 'B', 'C', 'D'):
        ansText = ca
    expl = str(it.get('answer_explanation') or it.get('explanation_md') or it.get('explanation')
               or it.get('expl') or '').strip()

    tags = ' / '.join([str(x) for x in rec['path'] if x][1:]) or ' / '.join([str(x) for x in rec['path'] if x])
    if it.get('tags'):
        tags = str(it['tags'])
    src = (src_text + ' · ' if src_text else '') + attr
    pid = it.get('id')
    return {
        'type': kind if kind in ('single', 'fill', 'comp') else 'comp',
        'subj': _pack_subj_of(ch, exam),
        'ch': ch,
        # 纯图片题：题干文字为空时给一句占位, 便于在题库列表里辨认
        'stem': stem or ('【图片题】' + (src_text or '题面见附图')),
        'opts': opts if kind == 'single' else [],
        'ans': ans if kind == 'single' else '',
        'ansText': ansText,
        'expl': expl,
        'src': src,
        'diff': 3 if it.get('is_core') or it.get('core') else int(it.get('diff') or 2),
        'img': '',
        'tags': tags[:200],
        'core': bool(it.get('is_core') or it.get('core')),
        'packId': None if pid is None else str(pid),
        'builtin': False,
        # 内嵌图片留到入库时落盘（预览阶段只统计, 不写文件）
        '_stemImgB64': it.get('stemImgB64') or it.get('imgB64') or '',
        '_ansImgB64': it.get('ansImgB64') or '',
    }, year, sn


_IMG_DATA_RE = re.compile(r'^data:image/(\w+);base64,(.+)$', re.S)


def _save_pack_img(b64, prefix, written):
    """把数据包里的 base64 图片落盘, 返回文件名; 失败返回 ''"""
    if not b64:
        return ''
    import base64
    s = str(b64).strip()
    m = _IMG_DATA_RE.match(s)
    if m:
        ext, payload = m.group(1).lower(), m.group(2)
    else:
        ext, payload = 'png', s        # 允许裸 base64
    if ext not in ('png', 'jpg', 'jpeg', 'gif', 'webp'):
        ext = 'png'
    try:
        raw = base64.b64decode(payload)
    except Exception:
        return ''
    if not raw:
        return ''
    name = prefix + '-' + uuid.uuid4().hex[:10] + '.' + ext
    with open(os.path.join(IMG_DIR, name), 'wb') as f:
        f.write(raw)
    written.append(name)
    return name


def _pack_read_request():
    """从 multipart 文件或 JSON body 里取出数据包。"""
    if 'file' in request.files:
        raw = request.files['file'].read()
        try:
            return json.loads(raw.decode('utf-8'))
        except UnicodeDecodeError:
            return json.loads(raw.decode('utf-8-sig'))
    body = request.get_json(force=True, silent=True)
    if body is None:
        raise ValueError('未收到数据包')
    return body.get('pack', body)


def _pack_target_exam(pack):
    """确定导入到哪门考试: 表单/查询参数 > 数据包里的 exam 字段 > 默认数学二。"""
    v = (request.form.get('exam') or request.args.get('exam') or '').strip()
    if not v and isinstance(pack, dict):
        v = str(pack.get('exam') or '').strip()
    alias = {'math1': 'math1', '1': 'math1', '数一': 'math1', '数学一': 'math1', '数学（一）': 'math1',
             'math2': 'math2', '2': 'math2', '数二': 'math2', '数学二': 'math2', '数学（二）': 'math2',
             '408': '408'}
    return alias.get(v, 'math2')


@app.route('/api/pack/preview', methods=['POST'])
def api_pack_preview():
    """预览数据包内容（不写库）: 统计题量/章节分布/真题年份/重复数。"""
    try:
        pack = _pack_read_request()
    except Exception as e:
        return jsonify({'ok': False, 'error': '数据包不是有效的 JSON: %s' % e}), 400
    attr = ''
    if isinstance(pack, dict):
        attr = str(pack.get('attribution') or pack.get('source') or '').strip()
    try:
        recs = _pack_extract(pack)
    except Exception as e:
        return jsonify({'ok': False, 'error': '数据包结构无法解析: %s' % e}), 400
    if not recs:
        return jsonify({'ok': False, 'error': '数据包里没有找到题目（应含 questions / items 数组）'}), 400
    exam = _pack_target_exam(pack)
    with _lock:
        data = load_data()
        have = set(q.get('packId') for q in data['questions'] if q.get('packId'))
    by_ch, types, years = {}, {}, {}
    dup = skip = 0
    n_stem_img = n_ans_img = 0
    for r in recs:
        q, year, sn = _pack_conv(r, attr or PACK_ATTR_DEFAULT, exam)
        if not q:
            skip += 1
            continue
        if q['packId'] and q['packId'] in have:
            dup += 1
            continue
        key = q['ch'] or '未指定'
        by_ch[key] = by_ch.get(key, 0) + 1
        types[q['type']] = types.get(q['type'], 0) + 1
        if q.get('_stemImgB64'):
            n_stem_img += 1
        if q.get('_ansImgB64'):
            n_ans_img += 1
        if year:
            years[str(year)] = years.get(str(year), 0) + 1
    return jsonify({'ok': True, 'exam': exam, 'total': len(recs), 'importable': sum(by_ch.values()),
                    'duplicate': dup, 'skipped': skip, 'byChapter': by_ch,
                    'byType': types, 'years': years, 'attribution': attr,
                    'stemImages': n_stem_img, 'ansImages': n_ans_img})


@app.route('/api/pack/import', methods=['POST'])
@locked
def api_pack_import():
    """导入数据包。已导入过的题(按 packId)自动跳过, 可反复导入增量包。
    数二真题按「年份 + 题号」自动挂到真题页对应格子上。"""
    try:
        pack = _pack_read_request()
    except Exception as e:
        return jsonify({'ok': False, 'error': '数据包不是有效的 JSON: %s' % e}), 400
    link_exam = True
    if isinstance(pack, dict) and pack.get('linkExam') is False:
        link_exam = False
    attr = ''
    if isinstance(pack, dict):
        attr = str(pack.get('attribution') or pack.get('source') or '').strip()
    attr = attr or PACK_ATTR_DEFAULT
    try:
        recs = _pack_extract(pack)
    except Exception as e:
        return jsonify({'ok': False, 'error': '数据包结构无法解析: %s' % e}), 400
    if not recs:
        return jsonify({'ok': False, 'error': '数据包里没有找到题目'}), 400

    exam = _pack_target_exam(pack)
    data = load_data()
    have = {q.get('packId'): q['id'] for q in data['questions'] if q.get('packId')}
    added = dup = skipped = linked = 0
    n_img = 0
    now = int(time.time())
    ex = data['exams'].setdefault(exam, {})
    max_n = 47 if exam == '408' else 23
    written = []          # 已落盘图片, 出错时回滚
    try:
        for r in recs:
            q, year, sn = _pack_conv(r, attr, exam)
            if not q:
                skipped += 1
                continue
            if q['packId'] and q['packId'] in have:
                dup += 1
                continue
            q['id'] = 'p-' + uuid.uuid4().hex[:10]
            q['created'] = now
            # 内嵌图片落盘
            stem_b64 = q.pop('_stemImgB64', '')
            ans_b64 = q.pop('_ansImgB64', '')
            if stem_b64:
                q['img'] = _save_pack_img(stem_b64, q['id'], written)
                if q['img']:
                    n_img += 1
            if ans_b64:
                q['ansImg'] = _save_pack_img(ans_b64, q['id'] + 'a', written)
                if q['ansImg']:
                    n_img += 1
            data['questions'].append(q)
            if q['packId']:
                have[q['packId']] = q['id']
            added += 1
            if link_exam and year and sn and 1 <= sn <= max_n:
                slots = ex.setdefault(str(year), {})
                slot = slots.setdefault(str(sn), {'st': 0, 'sc': None, 'ch': '', 'qid': None})
                if not slot.get('qid'):          # 已挂题面的不覆盖
                    slot['qid'] = q['id']
                    linked += 1
    except Exception as e:
        for fn in written:
            try:
                os.remove(os.path.join(IMG_DIR, fn))
            except OSError:
                pass
        return jsonify({'ok': False, 'error': '导入中断: %s' % e}), 400
    save_data(data)
    return jsonify({'ok': True, 'exam': exam, 'added': added, 'duplicate': dup,
                    'skipped': skipped, 'linked': linked, 'images': n_img,
                    'attribution': attr})


# ---------------------------------------------------------------- 备份

@app.route('/api/export')
def api_export():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.write(DATA_FILE, 'data.json')
        for fn in os.listdir(IMG_DIR):
            z.write(os.path.join(IMG_DIR, fn), 'images/' + fn)
    buf.seek(0)
    name = 'kaoyan-backup-' + time.strftime('%Y%m%d-%H%M%S') + '.zip'
    return send_file(buf, mimetype='application/zip', as_attachment=True, download_name=name)


@app.route('/api/import-backup', methods=['POST'])
@locked
def api_import_backup():
    if 'file' not in request.files:
        return jsonify({'ok': False, 'error': '未收到文件'}), 400
    raw = request.files['file'].read()
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
        names = z.namelist()
        if 'data.json' not in names:
            return jsonify({'ok': False, 'error': '备份包中缺少 data.json'}), 400
        data = json.loads(z.read('data.json').decode('utf-8'))
        if 'progress' not in data or 'questions' not in data:
            return jsonify({'ok': False, 'error': '备份数据格式不正确'}), 400
        save_data(data)
        for n in names:
            if n.startswith('images/') and not n.endswith('/'):
                base = os.path.basename(n)
                if base:
                    with open(os.path.join(IMG_DIR, base), 'wb') as f:
                        f.write(z.read(n))
    except zipfile.BadZipFile:
        return jsonify({'ok': False, 'error': '不是有效的 zip 备份包'}), 400
    return jsonify({'ok': True})


# ----------------------------------------------------------------

def open_browser():
    try:
        webbrowser.open('http://127.0.0.1:%d' % PORT)
    except Exception:
        pass


if __name__ == '__main__':
    init_data()
    print('=' * 46)
    print('  考研备考助手 (408 + 数学一/二) 已启动')
    print('  请在浏览器打开  http://127.0.0.1:%d' % PORT)
    print('  数据保存在: %s' % DATA_DIR)
    print('  按 Ctrl+C 退出')
    print('=' * 46)
    if os.environ.get('NO_BROWSER') != '1':
        threading.Timer(1.2, open_browser).start()
    app.run(host='127.0.0.1', port=PORT, debug=False, threaded=True)
