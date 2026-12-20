"""자막 가운데 위치 검사 (59차). 컷신 자막(<00>)에서 원문 글자(잉크)의 가로 중심과 번역 글자의 중심이 어긋난 것을 찾는다.

exe 규칙 (docs/exe-analysis.md 5절 "정렬"):
- msg_layout(0x1767B0) 이 줄마다 폭(0x02 때의 x)을 기록하고, 제어 코드로 정렬 방식을 정한다 (+0x1E96):
  [08] = 1, [10] = 5 -> 줄마다 가운데 (그리기 0x175719: x = 기준 - 그 줄 폭 / 2), 기준은 [08] 이 창 +0x94, [10] 이 256.
  [11] = 6 -> 가장 긴 줄 폭 / 2 만큼 왼쪽에서 모든 줄 시작 (0x17563E). [0F 00] = 2. 그 밖 0 -> 창 +0x90 에서 왼쪽 정렬.
- x 이동: [0B 00 lo hi] 상대, [0B 01 lo hi] 절대, [0B 10 lo hi] 부호 있는 상대 (배율 없음). 공백 0x01 = 8. 글자 폭 = 폭 표 (그리기 배율 1).
- 줄 폭에는 줄 앞뒤의 공백·이동도 들어가므로, 자동 가운데 정렬이어도 앞뒤 빈칸이 원문과 다르면 글자가 치우친다.
중심 = 기준에 대한 상대 위치. 원문과 번역의 줄 수가 같으면 줄끼리, 다르면 번역 각 줄을 원문 줄 중심의 평균과 비교한다.

사용: openkh_venv python -I -X utf8 tools/center_check.py [임계값=6] [-v]
"""
import os, re, sys
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import evmsg, evmsg_export as ex
import bubble_check as bc

SPACE = 8
ICON_W = 24          # [09 xx] 버튼 아이콘 (추정, 자막에는 거의 없음)
SCALE = 0.8333333    # 대화창은 0x174B30 이 +0x1B |= 2 -> 글자·공백 폭 x 0.8333 (글자마다 정수로 자름)


def off_draw(lo, hi):
    """대화창 배치(0x174B30 -> msg_layout r8=1) 의 [0B 00 lo hi] / [0B 10 lo hi] 값 (0x176CBA, 0x176C59):
    hi 의 부호 비트가 서면 -(lo) (부호+크기, 크기는 lo 한 바이트), 아니면 hi*256 + lo. msg_get_size(r8=0) 는 보통 2의 보수."""
    return -lo if hi >= 0x80 else (hi << 8) | lo


def off_bytes(v):
    """off_draw 의 역. -255 ~ 32767."""
    if v < 0:
        if v < -255:
            raise ValueError(v)
        return bytes([-v, 0xFF])
    return bytes([v & 0xFF, v >> 8])


def is_sub(m):
    """자막(컷신 자동 넘김, <00> 로 끝남) 인가. 자막과 말풍선 대사(<04>)는 배치 규칙이 다르다 (원문 통계, 59차):
    자막 = 배율 1, [0B 00] 2의 보수 / 말풍선 = 0x174B30 경로, 배율 0.8333, [0B 00] 부호+크기. [0B 10] 은 둘 다 부호+크기 (0x176C59)."""
    return m.endswith(b"\x00")


def lines_of(m, W):
    """(정렬 방식, [(앞 빈칸, 글자 폭, 줄 폭)])."""
    sub = is_sub(m)
    sc = 1.0 if sub else SCALE
    mode, out = 0, []
    x, first, last = 0, None, None
    i = 0

    def end_line():
        nonlocal x, first, last
        out.append((first if first is not None else x, (last - first) if first is not None else 0, x))
        x, first, last = 0, None, None

    while i < len(m):
        c = m[i]
        if c in (0x00, 0x04):
            break
        n = evmsg.code_len(m, i)
        if c == 0x02:
            end_line()
        elif c == 0x01 or c == evmsg.BAD_LEAD:
            x += int(SPACE * sc)
        elif c >= 0x20 or 0x19 <= c <= 0x1F:
            idx = c - 0x20 if c >= 0x20 else ((c << 8) | m[i + 1]) - 0x1820
            w = int(bc.sw(W, idx) * sc)
            if first is None:
                first = x
            x += w
            last = x
        elif c == 0x09:
            if first is None:
                first = x
            x += ICON_W
            last = x
        elif c == 0x0B:
            if m[i + 1] == 1:
                x = int.from_bytes(m[i + 2:i + 4], "little", signed=True)
            elif m[i + 1] == 0x00 and sub:
                x += int.from_bytes(m[i + 2:i + 4], "little", signed=True)
            elif m[i + 1] in (0x00, 0x10):
                x += off_draw(m[i + 2], m[i + 3])
        elif c == 0x08:
            mode = 1
        elif c == 0x10:
            mode = 5
        elif c == 0x11:
            mode = 6
        elif c == 0x0F and m[i + 1] == 0:
            mode = 2
        i += n
    end_line()
    return mode, out


def layout(m, W):
    """(정렬 방식, 비교 방식, 중심 목록).
    비교 방식: 'line' = 줄마다 가운데 (자동 [08]/[10], 또는 줄마다 손으로 맞춤) -> 줄 중심들,
               'block' = 모든 줄이 같은 시작에서 왼쪽 정렬된 묶음을 가운데에 둠 -> 글자 상자 중심 하나,
               None = 가운데 정렬이 아님 (보통 말풍선)."""
    mode, ls = lines_of(m, W)
    ink = [(lead, w, wl) for lead, w, wl in ls if w]
    if not ink:
        return mode, None, []
    wmax = max(l[2] for l in ls)
    if mode in (1, 5):
        return mode, "line", [-wl / 2 + lead + w / 2 for lead, w, wl in ink]
    if mode == 6:
        return mode, "block", [-wmax / 2 + (min(l[0] for l in ink) + max(l[0] + l[1] for l in ink)) / 2]
    if mode != 0:
        return mode, None, []
    leads = {l[0] for l in ink}
    lo = min(leads)
    # 같은 시작의 묶음: 자막(<00>)은 음수 시작, 말풍선은 -24 이하 (작은 음수는 말풍선 안 여백 조정)
    if len(leads) == 1 and (lo < 0 if is_sub(m) else lo <= -24):
        return mode, "block", [(lo + max(l[0] + l[1] for l in ink)) / 2]
    cs = [lead + w / 2 for lead, w, wl in ink]
    if len(ink) >= 2 and len(leads) >= 2 and max(cs) - min(cs) <= 6:
        return mode, "line", cs
    return mode, None, []


def layout_block(m, W, mode):
    """번역 쪽 글자 상자 중심 (원문이 묶음 방식일 때)."""
    _, ls = lines_of(m, W)
    ink = [l for l in ls if l[1]]
    wmax = max(l[2] for l in ls)
    base = -wmax / 2 if mode == 6 else 0
    return base + (min(l[0] for l in ink) + max(l[0] + l[1] for l in ink)) / 2


import build_ko
SUBL = build_ko.sub_left_keys()


def main(th=6, verbose=False):
    W = bc.width_table(os.path.join(bc.MOD, "exchange", "UK_kanji.knj"))
    We = bc.width_table(os.path.join(bc.DATA, "exchange", "UK_kanji.knj"))
    src = dict(ex.source_files())
    bad, seen, modes = [], set(), Counter()
    for rel in sorted(src):
        if not rel.endswith(".binl") or "/UK_" not in rel:
            continue
        mp = os.path.join(bc.MOD, *rel.split("/"))
        if not os.path.exists(mp):
            continue
        en_m, refd = ex.messages(rel, src[rel])
        ko_m = ex.messages(rel, open(mp, "rb").read(), root=bc.MOD)[0]
        if len(en_m) != len(ko_m):
            continue
        for n, (e, k) in enumerate(zip(en_m, ko_m)):
            if e == k:
                continue
            key = ex.key_of(e)
            if key in seen:
                continue
            seen.add(key)
            if not is_sub(e):            # 자막(<00>)만. 말풍선은 왼쪽 정렬이 기본이고 배치 경로도 다르다 (r8=1)
                continue
            me, how, ce = layout(e, We)
            if how is None and me == 0 and key in SUBL:       # 61차: 테두리 없는 왼쪽 시작 자막 = 묶음 가운데
                lsl = [l for l in lines_of(e, We)[1] if l[1]]
                if lsl:
                    how, ce = "block", [(min(l[0] for l in lsl) + max(l[0] + l[1] for l in lsl)) / 2]
            modes[(me, how)] += 1
            if not how:
                continue
            mk, _, ck = layout(k, W)
            if not ck:
                continue
            if how == "block":
                kb = layout_block(k, W, mk)
                dev = kb - ce[0]
            else:
                ref = ce if len(ce) == len(ck) else [sum(ce) / len(ce)] * len(ck)
                dev = max((b - a for a, b in zip(ref, ck)), key=abs)
            if abs(dev) > th:
                bad.append((abs(dev), dev, me, rel, n, key, evmsg.show(k)[:80]))
    print("정렬 방식별 메시지 수 (원문):", dict(modes))
    print(f"가운데에서 {th} 단위 넘게 어긋난 번역 메시지: {len(bad)}")
    for a, dev, mode, rel, n, key, txt in sorted(bad, reverse=True)[: None if verbose else 40]:
        print(f"{dev:+7.1f} m{mode} {key} {rel.split('/')[1]} #{n}  {txt}")
    return bad


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    main(float(args[0]) if args else 6, "-v" in sys.argv)
