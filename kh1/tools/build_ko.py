"""번역 표(translation/kh1_evmsg.tsv) -> mod/kh1 대화창 한글 적용본 생성.

만드는 것 (원본 data/kh1 에서 새로 만든다. 이전 실험 상태에 의존하지 않음):
  remastered/exchange/UK_kanji.knj/UK_kanji_knj0.dds  4096x4096, 1024 텍스처 배치 (docs/exe-analysis.md 5절)
      페이지 0 = 원본 DDS(512 배치)를 2배 확대해 왼쪽 위 2048 에. 한글은 빈 칸에 맑은 고딕으로 그림.
  exchange/UK_kanji.knj   폭 표(0x40080+idx) 에 배정 글자 폭
  remastered/**/U[KS]_*.binl  번역이 있는 메시지를 바꾼 파일. 번역이 없어진 파일이 mod 에 남아 있으면 원본으로 되돌림
  translation/build/glyph_map.tsv  글자 -> idx/코드 (확인용)
  시스템 글꼴 (40차, tools/sysfont.py): exchange/US_font_data_tbl.bin (1024 레코드),
      remastered/menu/uk/sysfont.bin/UK_sysfont_bin0.dds (2048), translation/build/sysfont_map.tsv.
      evmsg_export.SYSFONT_FILES 의 번역은 이 글자 코드로 넣는다.

주의: 이 DDS 는 텍스처가 1024x1024 일 때만 맞다. 게임마다 tools/re/mem.py tex2x 필요 (영구 처리 미정).

글자 배정: 번역에 쓰인 글자 중 원본 문자표(evmsg.LATIN)에 없는 것. 많이 쓰인 순서로
  idx 126~139 (1바이트 9E~AB) -> 224~479 (2바이트 19xx) -> 736~1343 (1Bxx~1Fxx) -> 221~223 (1바이트 FD~FF, 미검증)
  480~735 (1Axx) 는 msg_layout 이 공백 처리하므로 쓰지 않는다. 둘째 바이트 00/04 인 칸도 뺀다.

사용 (openkh_venv python -I):
  python tools/build_ko.py            확인만 (무엇을 쓸지 출력)
  python tools/build_ko.py --apply    mod/kh1 에 쓴다
  --layout jp   일본어판 배치 (21줄 x 24px, 1764칸). 셀을 세로 24/32 로 줄여 넣음. 게임에서는 mem.py tex2x ... jp 필요 (28차, 29차)
"""
import collections, glob, os, re, sys
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, os.path.dirname(__file__))
import allarea, evmsg, evmsg_export, knj_tex1024 as kt, moviesub, sysfont, tr_batch

ROOT = os.environ.get("KH1KO_ROOT") or os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA = os.path.join(ROOT, "data", "kh1")
MOD = os.path.join(ROOT, "mod", "kh1")
DDS_REL = "remastered/exchange/UK_kanji.knj/UK_kanji_knj0.dds"
KNJ_REL = "exchange/UK_kanji.knj"
MAP_OUT = os.path.join(ROOT, "translation", "build", "glyph_map.tsv")
SMAP_OUT = os.path.join(ROOT, "translation", "build", "sysfont_map.tsv")   # 시스템 글꼴 글자 (40차)

def make_pool(layout):
    count = kt.LAYOUTS[layout]["count"]
    # 172~216 = 악센트 라틴 (CC~F8). 영어 원문에서 쓰이지 않음 (2026-10-29 확인) -> 맨 뒤에 재사용
    pool = (list(range(126, 140)) + list(range(224, 480)) + list(range(736, count))
            + list(range(221, 224)) + list(range(172, 217)))
    # 2바이트 둘째 바이트가 메시지 끝 코드(0x00, 0x04)와 같은 칸은 피한다 (끝을 단순 검색하는 경로가 있을 수 있음, 미확인)
    return [i for i in pool if i < 224 or (i + 0x1820) & 0xFF not in (0x00, 0x04)]


FONT = r"C:\Windows\Fonts\malgun.ttf"
FONT_PX = 75            # 4096 DDS 기준 (PS2 1px = 4px). 18차(8배, 150px)와 같은 비율
HANGUL_WIDTH = 22       # 폭 표 값 (18차와 같음)
GLYPH_CX = 50           # 셀(96 폭) 안 가로 중심
GLYPH_BOTTOM = 107      # '사' 아래 끝: 18차 글리프 위치를 4배로 환산 (셀 96x128 기준)
OUTLINE = 4             # 검정 테두리 두께 (4096 기준 px). 원본 영문 테두리 약 1 PS2px
# 53차: 게임은 이 텍스처를 밉맵 없이 약 2.6배 줄여 그린다 (1080p 상점 문구 기준, 추정). 날카로운 획이 글자마다 1~2px 로
# 들쭉날쭉해지므로 (사용자 화면), 미리 살짝 흐리게 한 뒤 진하기를 되돌린다. 값은 축소 시뮬레이션으로 고름
SOFTEN, SOFTEN_GAIN = 1.3, 1.5
# jp 배치: 텍스처 셀은 24 높이지만 화면에는 32 높이로 그려진다 (28차 화면: 글자가 세로로 약 1.33배).
# 그래서 영어 배치(24x32)로 그린 셀을 세로만 24/32 로 줄여 넣는다 -> 화면에서는 원래 비율.
KNJ_JP_SIZE = 0x40800   # jp 배치 폭 표(1764칸)를 담는 크기 = 일본어판 kanji.knj 크기
TOKEN = re.compile(r"\[[^\]]*\]|\{[^}]*\}|<[^>]*>|\\n")


OFFSET = re.compile(r"\[0B (00|10) ([0-9A-F]{2}) ([0-9A-F]{2})\]")
ALIGN_CODES = ("[08]", "[10]", "[11]", "[0F 00]")


def _off(kind, lo, hi):
    """자막 배치의 x 이동 값 (59차, exe-analysis 5절): [0B 00] = 2의 보수 (msg_layout r8=0, 0x176CF9),
    [0B 10] = 항상 부호+크기, hi 부호 비트면 -(lo) (0x176C59)."""
    if kind == "10":
        return -lo if hi >= 0x80 else (hi << 8) | lo
    v = (hi << 8) | lo
    return v - 0x10000 if v >= 0x8000 else v


def _off_code(kind, v):
    if kind == "10":
        if not -255 <= v <= 0x7FFF:
            return None
        lo, hi = (-v, 0xFF) if v < 0 else (v & 0xFF, v >> 8)
    else:
        if not -0x8000 <= v <= 0x7FFF:
            return None
        lo, hi = v & 0xFF, (v >> 8) & 0xFF
    return f"[0B {kind} {lo:02X} {hi:02X}]"


def _box(text):
    """자막 글자 상자의 가로 중심 (배율 1, 줄은 \\n). 글자 = 폭 표 (한글 22), 공백 8, [0B] 이동 반영. 글자가 없으면 None."""
    lo_x, hi_x = None, None
    for line in tr_batch.lines(text):
        x = 0
        for tok in re.split(r"(\[[^\]]*\]|\{[^}]*\}|<[^>]*>)", line):
            if not tok:
                continue
            if tok[0] == "[":
                b = bytes.fromhex(tok[1:-1])
                if b[0] == 0x0B and len(b) == 4:
                    x = int.from_bytes(b[2:4], "little", signed=True) if b[1] == 1 else x + _off(f"{b[1]:02X}", b[2], b[3])
                continue
            if tok[0] == "<":
                continue
            for c in ([tok] if tok[0] == "{" else tok):
                if c == " ":
                    x += tr_batch.SPACE_W
                    continue
                w = tr_batch.KNJ_W[evmsg.CHAR_CODE[c] - 0x20] if c in evmsg.CHAR_CODE else tr_batch.HANGUL_W
                lo_x = x if lo_x is None else min(lo_x, x)
                x += w
                hi_x = x if hi_x is None else max(hi_x, x)
    return None if lo_x is None else (lo_x + hi_x) / 2


SUB_LEFT_KEYS = os.path.join(ROOT, "translation", "src", "sub_left_keys.txt")
_sub_left = None


def sub_left_keys():
    """테두리 없는 왼쪽 시작 자막 key (tools/bubble_check.py 가 스크립트에서 만든 목록, 61차). 없으면 빈 집합."""
    global _sub_left
    if _sub_left is None:
        try:
            _sub_left = {l.strip() for l in open(SUB_LEFT_KEYS, encoding="utf-8") if l.strip() and not l.startswith("#")}
        except OSError:
            _sub_left = set()
    return _sub_left


def _shift_lines(ko, d):
    """글자가 있는 줄마다 첫 글자 앞에 [0B 00 d] (자막 배치 = 2의 보수) 를 넣는다."""
    code = _off_code("00", d)
    out = []
    for line in ko.split("\\n"):
        if _box(line) is not None:
            parts = re.split(r"(\[[^\]]*\]|<[^>]*>)", line)
            for j, p in enumerate(parts):
                if p and p[0] not in "[<":
                    parts[j] = code + p
                    break
            line = "".join(parts)
        out.append(line)
    return "\\n".join(out)


def recenter(en, ko, key=None):
    """자막의 x 이동을 번역 폭에 맞춰, 번역 글자 상자의 가운데가 원문 글자 상자의 가운데와 같게 한다 (36차, 59차 다시 씀).
    대상: <00> 로 끝나고 (컷신 자막) 정렬 코드([08] 등)가 없으며, 글자가 있는 모든 줄이 같은 x 이동 코드로 시작하는 메시지.
      [0B 00 ..] 음수 = 기준점을 가운데로 쓴 자막 (원문 통계: 상자 중심 약 0~6), [0B 10 ..] = 장면마다 자리를 정한 자막.
    번역이 원문과 같은 코드를 그대로 쓸 때만 그 값을 (원문 중심 - 번역 중심) 만큼 옮긴다.
    36차 판은 [0B 10] 을 빼고, 앞뒤 공백까지 포함한 근사 폭으로 계산했다.
    61차: 이동 코드가 없는 테두리 없는 자막(sub_left_keys, 창 기준 왼쪽에서 시작)은 줄마다 앞에 이동을 넣어 같은 가운데로."""
    if not en.endswith("<00>") or any(c in en for c in ALIGN_CODES):
        return ko
    if key is not None and key in sub_left_keys() and "[0B " not in en and "[0B " not in ko:
        be, bk = _box(en), _box(ko)
        if be is None or bk is None or abs(be - bk) < 2:
            return ko
        return _shift_lines(ko, round(be - bk))

    def lead_codes(t):
        out = []
        for line in tr_batch.lines(t):
            if _box(line) is None:
                continue
            m = OFFSET.search(line)
            if not m or re.sub(r"\[[^\]]*\]", "", line[:m.start()]).strip():
                return None
            out.append(m.group(0))
        return out

    ce, ck = lead_codes(en), lead_codes(ko)
    if not ce or len(set(ce)) != 1 or not ck or set(ck) != set(ce):
        return ko
    kind, lo, hi = OFFSET.match(ce[0]).groups()
    v = _off(kind, int(lo, 16), int(hi, 16))
    if kind == "00" and v >= 0:
        return ko
    be, bk = _box(en), _box(ko)
    new = _off_code(kind, v + round(be - bk))
    return ko.replace(ce[0], new) if new else ko


def ev_files():
    """번역할 이벤트 파일 (데이터 상대 경로): 지역 이벤트 UK_<지역><a~z>.ev (영어판은 UK_ 만),
    보물상자 exchange/{UK,US}_treasure.ev (exe 'exchange/%s_treasure.ev'),
    짝 .binl 이 없는 스크립트 {UK,US}_<지역>_ard<n>.evdl (63차). 모두 머리 [+0xC] 메시지 블록.
    vm_run_b(0x1A38A0) 는 적재된 자산에서 id = 은행(0x3E8+n) 인 .binl 을 찾고, 없으면 스크립트 내장 블록을 쓴다
    (0x1A3BC0 검색, 0x1A3C08 cmove). 같은 폴더에 <언어>_<지역>_ard<0x3E8+n>.binl 이 없으면 내장 블록이 화면에 나온다."""
    fs = glob.glob(os.path.join(DATA, "remastered", "*.ard", "UK_*.ev"))
    fs += [p for p in (os.path.join(DATA, "exchange", f"{l}_treasure.ev") for l in ("UK", "US")) if os.path.exists(p)]
    for p in glob.glob(os.path.join(DATA, "remastered", "*.ard", "U[KS]_*_ard*.evdl")):
        m = re.fullmatch(r"(U[KS]_\w+_ard)([0-9a-f]+)\.evdl", os.path.basename(p))
        if m and not os.path.exists(os.path.join(os.path.dirname(p), f"{m[1]}{int(m[2], 16) + 0x3E8:x}.binl")):
            fs.append(p)
    return sorted(os.path.relpath(p, DATA).replace(os.sep, "/") for p in fs)


def ev_block(b):
    """(블록 위치, 메시지 목록) — 머리 [+0xC] = u32 개수 + 메시지."""
    off = int.from_bytes(b[0xC:0x10], "little")
    cnt = int.from_bytes(b[off:off + 4], "little")
    return off, evmsg.split_messages(b, off + 4, cnt)[0]


def ev_blocks(ko, gb):
    """{상대 경로: 새 파일 bytes}. 원문 key 로 번역을 찾는다 (짝 .binl 과 개수가 다른 파일이 있어 번호로 맞추지 않음)."""
    out = {}
    for rel in ev_files():
        b = open(os.path.join(DATA, rel), "rb").read()
        off, msgs = ev_block(b)
        new = [evmsg.encode(t, gb) if (t := ko.get(evmsg_export.key_of(m))) else m for m in msgs]
        if new == msgs:
            continue
        blk = len(new).to_bytes(4, "little") + b"".join(new)
        pos = (len(b) + 15) & ~15
        nb = bytearray(b + b"\0" * (pos - len(b)) + blk)
        nb += b"\0" * (-len(nb) % 16)
        nb[0xC:0x10] = pos.to_bytes(4, "little")
        out[rel] = bytes(nb)
    return out


def glyph_chars(text):
    return [c for c in TOKEN.sub("", text) if c not in evmsg.CHAR_CODE]


def render_cell(font, ch, baseline, cell_h):
    # 원본 글리프 구조 (30차 확인): RGB = 회색 128 x 채움 커버리지, 알파 = 윤곽(채움 + 테두리) 커버리지.
    # 테두리는 검정(RGB 0)으로 보이고 알파가 계조라 가장자리가 부드럽다.
    size = (kt.CELL_W * kt.SCALE, cell_h * kt.SCALE)
    fill, edge = Image.new("L", size, 0), Image.new("L", size, 0)
    ImageDraw.Draw(fill).text((GLYPH_CX, baseline), ch, font=font, fill=255, anchor="ms")
    ImageDraw.Draw(edge).text((GLYPH_CX, baseline), ch, font=font, fill=255, anchor="ms",
                              stroke_width=OUTLINE, stroke_fill=255)
    fill, edge = (m.filter(ImageFilter.GaussianBlur(SOFTEN)).point(lambda v: min(255, round(v * SOFTEN_GAIN)))
                  for m in (fill, edge))
    gray = fill.point(lambda v: (128 * v + 127) // 255)
    return Image.merge("RGBA", (gray, gray, gray, edge))


def main(apply, layout):
    POOL = make_pool(layout)
    cell_h = kt.LAYOUTS[layout]["cell_h"]
    print(f"배치 {layout}: {kt.LAYOUTS[layout]}")
    rows = evmsg_export.read_tsv(evmsg_export.OUT)
    ko = {k: recenter(r["en"], r["ko"], k) for k, r in rows.items() if r.get("ko")}
    loc = {p: (en, recenter(en, t)) for p, (en, t) in evmsg_export.read_loc().items()}   # 위치별 번역 (49차)
    moved = sum(ko[k] != rows[k]["ko"] for k in ko)
    print(f"가운데 정렬 자막 오프셋 보정: {moved}개")

    # 1. 글자 배정. 파일 종류별로 센다: 대화창 글꼴 / 시스템 글꼴 / 공유 (42차: 대화창 [0E xx] 가 끼워 넣는
    #    아이템·어빌리티 이름은 두 글꼴에서 같은 코드여야 하므로 두 글꼴 모두 쓸 수 있는 idx 에 먼저 둔다)
    freq, sfreq, shared = collections.Counter(), collections.Counter(), collections.Counter()
    for rel, b in evmsg_export.source_files():
        msgs, refd = evmsg_export.messages(rel, b)
        cnt = sfreq if rel in evmsg_export.SYSFONT_FILES else freq
        for i in refd:
            for c in glyph_chars(evmsg_export.lookup(ko, loc, rel, i, msgs[i]) or ""):
                cnt[c] += 1
                if rel in evmsg_export.SHARED_FILES:
                    shared[c] += 1
    for t in moviesub.texts():             # 영상 자막 (대화창 글꼴, mem.py 가 게임 안에 붙인다)
        for c in glyph_chars(t):
            freq[c] += 1
    order =lambda f: sorted(f, key=lambda c: (-f[c], c))
    s_idx = sysfont.slot_indices()
    both = [i for i in s_idx if i in set(POOL)]
    if len(shared) > len(both):
        sys.exit(f"공유 글자 {len(shared)}개 > 공유 칸 {len(both)}개")
    fixed = dict(zip(order(shared), both))
    chars = order(freq)
    dchars = [c for c in chars if c not in fixed]
    dpool = [i for i in POOL if i not in set(fixed.values())]
    if len(dchars) > len(dpool):
        sys.exit(f"글자 {len(dchars)}개 > 칸 {len(dpool)}개 (공유 {len(fixed)}개 별도)")
    assign = dict(fixed)
    assign.update(zip(dchars, dpool))
    chars = list(fixed) + dchars
    for c in fixed:
        freq.setdefault(c, 0)
    gbytes = {c: evmsg.idx_to_bytes(i) for c, i in assign.items()}
    print(f"번역 {len(ko)}줄, 대화창 글자 {len(chars)}개 (공유 {len(fixed)}개 포함, 칸 {len(POOL)}개 중)")

    # 1-1. 시스템 글꼴 글자 배정 (SYSFONT_FILES 의 번역만). 공유 글자는 같은 idx
    area_tr = allarea.read_tsv()           # 장소 이름 (42차): 시스템 글꼴 레코드를 Shift-JIS 가짜 코드로 찾는다
    for c in allarea.chars(area_tr):
        sfreq[c] += 1
    schars = order(sfreq)
    s_tbl, s_hdr, s_img, s_gbytes, s_placed = sysfont.build(schars, fixed)
    print(f"시스템 글꼴: 글자 {len(schars)}개 (공유 {len(fixed)}개 포함)")

    area_codes = {c: sysfont.sjis_code(i) for c, i, _, _ in s_placed}
    area_rel = allarea.REL
    area_bytes = allarea.build(open(os.path.join(DATA, area_rel), "rb").read(), area_tr, area_codes)
    print(f"장소 이름: {len(area_tr)}개, {len(area_bytes)}B")

    # 2. 메시지
    out_files = {}
    restore = []
    for rel, b in evmsg_export.source_files():
        msgs, refd = evmsg_export.messages(rel, b)
        gb = s_gbytes if rel in evmsg_export.SYSFONT_FILES else gbytes
        new = [evmsg.encode(t, gb) if i in refd and (t := evmsg_export.lookup(ko, loc, rel, i, m)) else m
               for i, m in enumerate(msgs)]
        for r, nb in evmsg_export.rebuild(rel, b, new).items():
            ob = b if r == rel else open(os.path.join(DATA, r), "rb").read()
            mp = os.path.join(MOD, r)
            if nb != ob:
                out_files[r] = nb
                if r in evmsg_export.OFS_PAIRS and len(nb) > len(ob):
                    print(f"  경고: {r} 크기 {len(ob)} -> {len(nb)} (로더 버퍼 미확인)")
            elif os.path.exists(mp) and open(mp, "rb").read() != ob:
                restore.append(r)
    print(f"대사 파일: 생성/갱신 {len(out_files)}, 원본으로 되돌림 {len(restore)}")

    # 2-1. 지역 이벤트 파일(UK_<지역><a~z>.ev)의 내장 메시지 블록 (62차).
    #      ev_load_msgs_scripts(0x1A43A0) 가 머리 [+0xC] 의 블록(u32 개수 + 메시지)으로 msg_ptr_tbl 을 채운다.
    #      지역에 들어가며 a.ev 를 다시 읽으면 .binl 덮어쓰기 없이 이 블록이 보여서 장소 이름·조사 메시지가 영어로 남았다.
    #      한국어 블록을 파일 끝(16 정렬)에 붙이고 [+0xC] 만 바꾼다. 원래 블록과 다른 구역은 그대로 둔다.
    n_ev = 0
    for rel, nb in ev_blocks(ko, gbytes).items():
        out_files[rel] = nb
        n_ev += 1
    print(f"이벤트 파일 내장 메시지 (.ev, 짝 없는 .evdl): {n_ev}개")

    # 3. DDS
    hdr, base = kt.read_dds(os.path.join(DATA, DDS_REL))
    tex = Image.new("RGBA", (kt.SIZE, kt.SIZE), (0, 0, 0, 0))
    up = base.resize((kt.SIZE // 2, kt.SIZE // 2), Image.BICUBIC)   # 원본 페이지 0 (512 배치) 을 4배로
    cw, ch0, chl = kt.CELL_W * kt.SCALE, 32 * kt.SCALE, cell_h * kt.SCALE
    fit = (lambda im: im) if layout == "en" else (lambda im: im.resize((cw, chl), Image.LANCZOS))
    if layout == "en":
        tex.paste(up, (0, 0))
    else:
        for i in range(221):
            r, c = divmod(i, kt.COLS)
            tex.paste(fit(up.crop((c * cw, r * ch0, (c + 1) * cw, (r + 1) * ch0))), kt.cell_box(i, layout)[:2])
    font = ImageFont.truetype(FONT, FONT_PX)
    probe = Image.new("L", (96, 128), 0)
    ImageDraw.Draw(probe).text((GLYPH_CX, 100), "사", font=font, fill=255, anchor="ms")
    baseline = 100 + GLYPH_BOTTOM - probe.getbbox()[3]
    for c, i in assign.items():
        tex.paste(fit(render_cell(font, c, baseline, 32)), kt.cell_box(i, layout)[:2])

    # 4. 폭 표
    knj = bytearray(open(os.path.join(DATA, KNJ_REL), "rb").read())
    if layout == "jp":
        knj += bytes(max(0, KNJ_JP_SIZE - len(knj)))
    for c, i in assign.items():
        w = HANGUL_WIDTH if "\uac00" <= c <= "\ud7a3" else max(1, round(font.getlength(c) / kt.SCALE))
        knj[kt.WIDTH_TBL + i] = w

    if not apply:
        print("확인만 함 (--apply 로 쓰기)")
        for c in chars[:40]:
            print(f"  {c} idx {assign[c]} 코드 {gbytes[c].hex()} 빈도 {freq[c]}")
        return
    os.makedirs(os.path.dirname(MAP_OUT), exist_ok=True)
    with open(MAP_OUT, "w", encoding="utf-8", newline="\n") as fp:
        fp.write("char\tidx\tcode\tfreq\n")
        for c in chars:
            fp.write(f"{c}\t{assign[c]}\t{gbytes[c].hex()}\t{freq[c]}\n")
    for rel in (DDS_REL, KNJ_REL, sysfont.TBL_REL, area_rel):    # 빈 mod 폴더에서도 (설치 프로그램)
        os.makedirs(os.path.dirname(os.path.join(MOD, rel)), exist_ok=True)
    kt.write_dds(os.path.join(MOD, DDS_REL), hdr, tex)
    open(os.path.join(MOD, KNJ_REL), "wb").write(knj)
    with open(SMAP_OUT, "w", encoding="utf-8", newline="\n") as fp:
        fp.write("char\tidx\tcode\tx\ty\n")
        for c, i, x, y in s_placed:
            fp.write(f"{c}\t{i}\t{s_gbytes[c].hex()}\t{x}\t{y}\n")
    os.makedirs(os.path.dirname(os.path.join(MOD, sysfont.DDS_REL)), exist_ok=True)
    kt.write_dds(os.path.join(MOD, sysfont.DDS_REL), s_hdr, s_img)
    open(os.path.join(MOD, sysfont.TBL_REL), "wb").write(s_tbl[:sysfont.FILE_REC * 16])   # 게임이 읽는 앞 1024
    open(sysfont.FULL_OUT, "wb").write(s_tbl)                                             # 나머지는 mem.py 가 붙인다 (43차)
    open(os.path.join(MOD, area_rel), "wb").write(area_bytes)
    moviesub.write(moviesub.build(gbytes))
    for rel, nb in out_files.items():
        os.makedirs(os.path.dirname(os.path.join(MOD, rel)), exist_ok=True)
        open(os.path.join(MOD, rel), "wb").write(nb)
    for rel in restore:
        open(os.path.join(MOD, rel), "wb").write(open(os.path.join(DATA, rel), "rb").read())
    print(f"썼음: DDS, {KNJ_REL}, 대사 {len(out_files)}, 되돌림 {len(restore)}, {MAP_OUT}")


if __name__ == "__main__":
    a = sys.argv[1:]
    main("--apply" in a, a[a.index("--layout") + 1] if "--layout" in a else "en")
