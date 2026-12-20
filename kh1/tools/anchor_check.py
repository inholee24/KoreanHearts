"""열 위치 검사 (60차): 줄 중간의 x 이동 뒤에 오는 글자(열)의 시작 x 가 원문과 번역에서 다른 메시지를 찾는다.
영어판은 "Difficulty:[이동][값]" 처럼 앞 글자 폭에 맞춰 이동값을 정해 열(값, 콜론, 숫자 등)을 맞춘다.
번역이 원문 이동값을 그대로 쓰면 앞 글자 폭이 달라 열이 어긋난다.

규칙 (docs/exe-analysis.md):
- UI(시스템) 글꼴: 코드 길이 evmsg.code_len_ui, [0D lo hi] x 이동 (배율 없음, 2의 보수), [0C n] 크기 n/24 (FF = 24),
  글자 폭 = 표 +6 x 크기, 공백 0x01 = 5 x 크기, [0A] = 값 끼워 넣기 (열의 시작으로 본다). 줄 = 0x02.
- 대화창 글꼴: [0B 00|10 lo hi] 이동 (자막 <00> 은 2의 보수 배율 1, 그 밖은 측정 배율 0.8333; [0B 10] 은 부호+크기), 0x02 줄.
"열" = 같은 줄에서 글자 뒤에 x 이동이 오고 그 뒤에 시작하는 글자/값.

사용: openkh_venv python -I -X utf8 tools/anchor_check.py [임계값=3]
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import evmsg, evmsg_export as ex, sysfont
import bubble_check as bc, center_check as cc

ROOT = bc.ROOT
UI_TBL_EN = os.path.join(ROOT, "data", "kh1", sysfont.TBL_REL)
UI_TBL_KO = os.path.join(ROOT, "translation", "build", "sysfont_tbl_full.bin")
UI_FILES = ex.SYSFONT_FILES | set(ex.V361) | set(ex.KMB)


def ui_anchors(m, tbl):
    """[(줄, 열 시작 x, 이동 코드 위치)]"""
    out, x, line, size, seen_text, pending = [], 0, 0, 24, False, None
    i = 0
    while i < len(m):
        c = m[i]
        if c in evmsg.UI_END:
            break
        n = evmsg.code_len_ui(m, i)
        if c == 0x02:
            line, x, seen_text, pending = line + 1, 0, False, None
        elif c == 0x0D:
            x += int.from_bytes(m[i + 1:i + 3], "little", signed=True)
            if seen_text:
                pending = i
        elif c in (0x11, 0x13):          # x 절대 위치 (ui_font_draw 0x2D00C5): 앞 글자 폭과 무관
            x, seen_text, pending = int.from_bytes(m[i + 1:i + 3], "little", signed=True), False, None
        elif c == 0x0C:
            size = 24 if m[i + 1] == 0xFF else m[i + 1]
        elif c == 0x01:
            x += 5 * size / 24
        elif c == 0x0A or c >= 0x20 or (0x15 <= c <= 0x1F and c != 0x18):
            if pending is not None:
                out.append((line, x, pending))
                pending = None
            if c != 0x0A:
                idx = c - 0x20 if c >= 0x20 else ((c << 8) | m[i + 1]) - 0x1820
                x += (tbl[idx * 16 + 6] if idx * 16 + 6 < len(tbl) else 16) * size / 24
            seen_text = True
        i += n
    return out


def dlg_anchors(m, W):
    sub = cc.is_sub(m)
    sc = 1.0 if sub else cc.SCALE
    out, x, line, seen_text, pending = [], 0, 0, False, None
    i = 0
    while i < len(m):
        c = m[i]
        if c in (0x00, 0x04):
            break
        n = evmsg.code_len(m, i)
        if c == 0x02:
            line, x, seen_text, pending = line + 1, 0, False, None
        elif c == 0x0B and m[i + 1] in (0x00, 0x10):
            v = int.from_bytes(m[i + 2:i + 4], "little", signed=True) if (m[i + 1] == 0 and sub) else cc.off_draw(m[i + 2], m[i + 3])
            x += v
            if seen_text:
                pending = i
        elif c == 0x01:
            x += int(8 * sc)
        elif c >= 0x20 or 0x19 <= c <= 0x1F:
            if pending is not None:
                out.append((line, x, pending))
                pending = None
            idx = c - 0x20 if c >= 0x20 else ((c << 8) | m[i + 1]) - 0x1820
            x += int(bc.sw(W, idx) * sc)
            seen_text = True
        i += n
    return out


def main(th=3):
    te, tk = open(UI_TBL_EN, "rb").read(), open(UI_TBL_KO, "rb").read()
    We = bc.width_table(os.path.join(bc.DATA, "exchange", "UK_kanji.knj"))
    Wk = bc.width_table(os.path.join(bc.MOD, "exchange", "UK_kanji.knj"))
    src = dict(ex.source_files())
    bad, seen = [], set()
    for rel in sorted(src):
        if "/UK_" not in rel and "exchange/UK" not in rel:
            continue
        mp = os.path.join(bc.MOD, *rel.split("/"))
        if not os.path.exists(mp):
            continue
        try:
            en_m = ex.messages(rel, src[rel])[0]
            ko_m = ex.messages(rel, open(mp, "rb").read(), root=bc.MOD)[0]
        except Exception:
            continue
        ui = rel in UI_FILES
        for n, (e, k) in enumerate(zip(en_m, ko_m)):
            if e == k or ex.key_of(e) in seen:
                continue
            seen.add(ex.key_of(e))
            ae = ui_anchors(e, te) if ui else dlg_anchors(e, We)
            if not ae:
                continue
            ak = ui_anchors(k, tk) if ui else dlg_anchors(k, Wk)
            if len(ae) != len(ak):
                bad.append((999, rel, n, "열 개수 다름", ae, ak, k, ui))
                continue
            d = max((abs(b[1] - a[1]) for a, b in zip(ae, ak)), default=0)
            if d > th:
                bad.append((d, rel, n, "", ae, ak, k, ui))
    print(f"열 위치가 {th} 넘게 어긋난 메시지: {len(bad)}")
    for d, rel, n, note, ae, ak, k, ui in sorted(bad, key=lambda t: -t[0]):
        show = evmsg.show(k, ui=ex.ui(rel))[:70]
        print(f"{d:6.1f} {'UI ' if ui else '대화'} {rel.split('/')[-1]} #{n} {note} 원문 {[round(a[1]) for a in ae]} 번역 {[round(a[1]) for a in ak]}  {show}")
    return bad


if __name__ == "__main__":
    main(float(sys.argv[1]) if len(sys.argv) > 1 else 3)
