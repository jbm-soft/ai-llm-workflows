from __future__ import annotations

import os
import re
import itertools
from typing import Dict, List, Optional, Tuple

import openpyxl
from openpyxl.worksheet.worksheet import Worksheet

from .lottery_logic import ApplicantGroup


REQUIRED_BASE_COLUMN_NAMES = ["No", "핸드폰번호", "주문자명", "생년월일"]
# 사용처마다 “매수” 또는 “수량” 헤더를 쓸 수 있으므로 둘 다 허용합니다.
AMOUNT_COLUMN_ALIASES = ["매수", "수량"]


def _is_empty(v: object) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return v.strip() == ""
    # Excel에서 숫자 대신 NaN이 올 수 있는 경우(다만 openpyxl에서는 드묾)
    try:
        if isinstance(v, float) and v != v:  # NaN
            return True
    except Exception:
        pass
    return False


def _to_clean_str(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    return str(v).strip()


def normalize_phone(v: object) -> str:
    """
    핸드폰번호는 문자열로 취급하여 앞의 0이 사라지지 않도록 최대한 보정한 뒤,
    결과를 기본 포맷 `000-0000-0000`(하이픈 포함)으로 반환합니다.

    (단, 엑셀에서 숫자형으로 저장되어 이미 0이 유실된 경우는 복구가 불가능할 수 있습니다.)
    """

    if _is_empty(v):
        raise ValueError("핸드폰번호가 비어 있습니다.")

    if isinstance(v, (int, float)) and not isinstance(v, bool):
        # openpyxl은 숫자형일 때 int/float로 읽힐 수 있습니다.
        if isinstance(v, float):
            if not v.is_integer():
                raise ValueError("핸드폰번호는 숫자여도 정수 형태여야 합니다.")
            v = int(v)
        v_str = str(v)
    else:
        v_str = _to_clean_str(v)

    # 하이픈/공백 제거
    digits = re.sub(r"\D+", "", v_str)
    if digits == "":
        raise ValueError("핸드폰번호 형식이 올바르지 않습니다.")

    # 모바일 번호는 보통 11자리(예: 010XXXXXXXX)이므로 11자리로 보정합니다.
    # (엑셀에서 앞의 0이 유실되면 10자리로 읽힐 수 있어서 zfill로 복구를 시도)
    if len(digits) < 11:
        digits = digits.zfill(11)
    elif len(digits) > 11:
        # 길면 마지막 11자리를 사용(최악의 경우 방어)
        digits = digits[-11:]

    # 기본 포맷: 3-4-4
    return f"{digits[0:3]}-{digits[3:7]}-{digits[7:11]}"


def normalize_dob(v: object) -> str:
    """
    생년월일은 문자열로 취급하여 앞의 0이 사라지지 않도록 최대한 보정합니다.
    결과를 기본 포맷 “6자리”로 반환합니다. (기본적으로 YYMMDD)
    """

    if _is_empty(v):
        raise ValueError("생년월일이 비어 있습니다.")

    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if isinstance(v, float):
            if not v.is_integer():
                raise ValueError("생년월일은 숫자여도 정수 형태여야 합니다.")
            v = int(v)
        v_str = str(v)
    else:
        v_str = _to_clean_str(v)

    digits = re.sub(r"\D+", "", v_str)
    if digits == "":
        raise ValueError("생년월일 형식이 올바르지 않습니다.")

    # 기본 요구사항: 6자리(YYMMDD).
    # 입력이 YYYYMMDD(8자리)면 마지막 6자리를 사용합니다.
    if len(digits) >= 6:
        return digits[-6:]
    return digits.zfill(6)


def parse_int_amount(v: object) -> int:
    if _is_empty(v):
        raise ValueError("수량 값이 비어 있습니다.")
    if isinstance(v, bool):
        raise ValueError("수량 값 형식이 올바르지 않습니다.")
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        if not v.is_integer():
            raise ValueError("수량은 정수여야 합니다.")
        return int(v)

    v_str = _to_clean_str(v)
    v_str = v_str.replace(",", "")
    if not re.fullmatch(r"-?\d+", v_str):
        raise ValueError("수량은 숫자(정수)여야 합니다.")
    return int(v_str)


def _looks_like_name(s: str) -> bool:
    s = s.strip()
    if s == "":
        return False
    # 숫자/기호 위주면 이름일 가능성이 낮음
    digits = re.sub(r"\D+", "", s)
    if len(digits) >= max(4, int(len(s) * 0.7)):
        return False
    # 한글/영문이 1자라도 있으면 강하게 가중
    if re.search(r"[A-Za-z가-힣]", s):
        return True
    # 그 외(이모지/특수문자만 등)는 제외
    return False


def _score_column_as(ws: Worksheet, col_idx_0based: int, kind: str, sample_rows: int = 50) -> float:
    """
    kind: "phone" | "dob" | "name" | "amount"

    0~1 사이 점수에 가깝게: 성공 비율 기반 + 소폭 보정.
    """

    max_row = ws.max_row
    start = 2
    end = min(max_row, start + sample_rows - 1)

    non_empty = 0
    success = 0

    for r in range(start, end + 1):
        v = ws.cell(row=r, column=col_idx_0based + 1).value
        if _is_empty(v):
            continue
        non_empty += 1
        try:
            if kind == "phone":
                normalize_phone(v)
                success += 1
            elif kind == "dob":
                normalize_dob(v)
                success += 1
            elif kind == "amount":
                amt = parse_int_amount(v)
                if amt >= 0:
                    success += 1
            elif kind == "name":
                s = _to_clean_str(v)
                if _looks_like_name(s):
                    success += 1
            else:
                raise ValueError("unknown kind")
        except Exception:
            continue

    if non_empty == 0:
        return 0.0

    ratio = success / non_empty

    # name은 너무 관대해질 수 있어 약간 보수적으로
    if kind == "name":
        ratio *= 0.95

    # 표본이 너무 적으면 신뢰도 낮춤
    if non_empty < 5:
        ratio *= 0.7

    return float(ratio)


def _infer_core_columns_without_headers(ws: Worksheet, max_col: int, no_idx: int, amount_idx: int) -> List[int]:
    """
    헤더가 신뢰할 수 없을 때, 데이터 패턴으로 phone/name/dob 열을 추론합니다.

    반환: [no_idx, phone_idx, name_idx, dob_idx, amount_idx] (0-based)
    """

    # 질문 맥락상 2~4열이 바뀌는 케이스가 핵심이므로,
    # 우선 B~D(1..3)를 1순위 후보로 두고, 부족하면 전체로 확장합니다.
    preferred = [i for i in [1, 2, 3] if 0 <= i < max_col]
    fallback = [i for i in range(max_col) if i not in {no_idx, amount_idx}]
    candidates = preferred if len(preferred) >= 3 else fallback

    # 후보가 부족하면(컬럼이 적거나) 전체에서 추정
    if len(candidates) < 3:
        candidates = fallback

    # 각 열 점수
    phone_scores = {i: _score_column_as(ws, i, "phone") for i in candidates}
    dob_scores = {i: _score_column_as(ws, i, "dob") for i in candidates}
    name_scores = {i: _score_column_as(ws, i, "name") for i in candidates}

    # 3개 열 배정(서로 다른 열) 최대 점수 조합을 탐색(후보가 작아서 완전탐색으로 충분)
    best = None  # type: Optional[Tuple[float, int, int, int]]
    for p in candidates:
        for d in candidates:
            if d == p:
                continue
            for n in candidates:
                if n == p or n == d:
                    continue
                score = phone_scores[p] + dob_scores[d] + name_scores[n]
                if best is None or score > best[0]:
                    best = (score, p, n, d)

    if best is None:
        # 최후의 수단: 기존 기본값
        return [0, 1, 2, 3, 4]

    total_score, phone_idx, name_idx, dob_idx = best

    # 최소 신뢰도 컷: phone/dob는 패턴이 강하므로 각각 0.4 이상을 기대
    if phone_scores[phone_idx] < 0.4 or dob_scores[dob_idx] < 0.4:
        # 그래도 진행은 하되, 기존 기본값으로 후퇴(예측 실패 시 오류를 더 빨리 보여주기 위함)
        return [0, 1, 2, 3, 4]

    return [no_idx, phone_idx, name_idx, dob_idx, amount_idx]


def _try_parse_row_fields(
    ws: Worksheet,
    r: int,
    no_idx: int,
    amount_idx: int,
    phone_idx: int,
    name_idx: int,
    dob_idx: int,
    flexible_core_indices: List[int],
) -> Tuple[str, str, str, int, str]:
    """
    한 행에서 (phone,name,dob,amount,no_str)을 뽑습니다.

    - 1차: 주어진 (phone_idx,name_idx,dob_idx)로 파싱
    - 실패 시: flexible_core_indices(보통 2~4열 후보)에서 phone/name/dob를 모든 순열로 대입해 파싱 시도
    """

    no_cell = ws.cell(row=r, column=no_idx + 1).value
    amount_cell = ws.cell(row=r, column=amount_idx + 1).value

    def _no_str_from_cell() -> str:
        s = _to_clean_str(no_cell)
        return s if s != "" else f"row{r}"

    # amount는 고정 열로 먼저 검증(없으면 이 행은 성립 불가)
    if _is_empty(amount_cell):
        raise ValueError("수량 값이 비어 있습니다.")
    amount = parse_int_amount(amount_cell)
    if amount < 0:
        raise ValueError("수량 값은 음수가 될 수 없습니다.")

    def _parse_with_indices(p_idx: int, n_idx: int, d_idx: int) -> Tuple[str, str, str]:
        phone_cell = ws.cell(row=r, column=p_idx + 1).value
        name_cell = ws.cell(row=r, column=n_idx + 1).value
        dob_cell = ws.cell(row=r, column=d_idx + 1).value

        if _is_empty(phone_cell) or _is_empty(name_cell) or _is_empty(dob_cell):
            raise ValueError("필수 데이터가 비어 있습니다.")

        # 행 단위 자동판별에서는 형식이 섞여도 오인식이 최소화되도록
        # phone/dob에 추가적인 “그럴듯함” 제약을 둡니다.
        phone_digits = re.sub(r"\D+", "", _to_clean_str(phone_cell))
        dob_digits = re.sub(r"\D+", "", _to_clean_str(dob_cell))

        # 휴대폰: 보통 10~11자리이며 01로 시작(010/011 등)
        if not (len(phone_digits) in (10, 11) and phone_digits.startswith("01")):
            raise ValueError("핸드폰번호 형식이 올바르지 않습니다.")
        phone = normalize_phone(phone_cell)

        name = _to_clean_str(name_cell)
        if name == "" or not _looks_like_name(name):
            raise ValueError("주문자명 형식이 올바르지 않습니다.")

        # 생년월일: 6(YYMMDD) 또는 8(YYYYMMDD)자리만 허용하고, 월/일 범위 검증
        if len(dob_digits) not in (6, 8):
            raise ValueError("생년월일 형식이 올바르지 않습니다.")
        mmdd = dob_digits[-4:]
        mm = int(mmdd[0:2])
        dd = int(mmdd[2:4])
        if not (1 <= mm <= 12 and 1 <= dd <= 31):
            raise ValueError("생년월일 형식이 올바르지 않습니다.")
        dob = normalize_dob(dob_cell)
        return phone, name, dob

    # 1차: 기본 매핑
    try:
        phone, name, dob = _parse_with_indices(phone_idx, name_idx, dob_idx)
        return phone, name, dob, amount, _no_str_from_cell()
    except Exception:
        pass

    # 2차: 행 단위 재매핑(순열)
    core_candidates = [i for i in flexible_core_indices if i not in {no_idx, amount_idx}]
    for p_idx, n_idx, d_idx in itertools.permutations(core_candidates, 3):
        try:
            phone, name, dob = _parse_with_indices(p_idx, n_idx, d_idx)
            return phone, name, dob, amount, _no_str_from_cell()
        except Exception:
            continue

    raise ValueError("핸드폰번호/주문자명/생년월일 열을 이 행에서 자동 판별하지 못했습니다.")


def _build_column_indices(ws: Worksheet) -> List[int]:
    """
    첫 행의 헤더가 REQUIRED_COLUMN_NAMES 를 정확히 포함하면 그 위치를 사용하고,
    그렇지 않으면 (우선) 데이터 패턴으로 2~4열의 phone/name/dob를 추론합니다.
    그래도 추론이 어렵다면 A~E(0~4) 순서를 기본으로 사용합니다.
    다만, 전체 컬럼 수가 5 미만이면 오류를 발생시킵니다.
    """

    max_col = ws.max_column
    if max_col < 5:
        raise ValueError("엑셀에 필수 컬럼(최소 5개: No~수량)이 누락되어 있습니다.")

    header_cells = [ws.cell(row=1, column=i + 1).value for i in range(max_col)]
    normalized_headers = [(_to_clean_str(h) if h is not None else "") for h in header_cells]

    # 헤더 이름 기반 인덱스 찾기 시도
    idx_map: Dict[str, int] = {}
    for req in REQUIRED_BASE_COLUMN_NAMES:
        for i, h in enumerate(normalized_headers[:max_col]):
            if h == req:
                idx_map[req] = i
                break

    amount_idx: Optional[int] = None
    for alias in AMOUNT_COLUMN_ALIASES:
        for i, h in enumerate(normalized_headers[:max_col]):
            if h == alias:
                amount_idx = i
                break
        if amount_idx is not None:
            break

    if all(req in idx_map for req in REQUIRED_BASE_COLUMN_NAMES) and amount_idx is not None:
        return [idx_map[name] for name in REQUIRED_BASE_COLUMN_NAMES] + [amount_idx]

    # 헤더 기반 추론이 실패했을 때의 대응:
    # - No 헤더가 있으면 그 위치, 없으면 첫 번째 컬럼을 No로 간주
    # - 수량 헤더가 있으면 그 위치, 없으면 다섯 번째 컬럼(E)을 수량으로 간주
    no_idx = idx_map.get("No", 0)
    amount_idx_fallback = amount_idx if amount_idx is not None else 4

    # 기본 범위에서 벗어나면 안전하게 기본값으로
    if no_idx < 0 or no_idx >= max_col:
        no_idx = 0
    if amount_idx_fallback < 0 or amount_idx_fallback >= max_col:
        amount_idx_fallback = 4

    inferred = _infer_core_columns_without_headers(ws, max_col=max_col, no_idx=no_idx, amount_idx=amount_idx_fallback)
    return inferred


def load_and_group_excel(excel_path: str) -> List[ApplicantGroup]:
    """
    업로드된 엑셀을 읽어 동일인(핸드폰번호 + 주문자명 + 생년월일) 기준으로 합산합니다.
    """

    if not excel_path or not os.path.exists(excel_path):
        raise ValueError("업로드한 엑셀 파일을 찾을 수 없습니다.")

    try:
        wb = openpyxl.load_workbook(excel_path, data_only=True, read_only=True)
    except Exception as e:
        raise ValueError(f"엑셀 파일 읽기에 실패했습니다: {e}") from e

    ws = wb.active
    col_indices = _build_column_indices(ws)  # [No, phone, name, dob, amount] in 0-based

    # 그룹 누적: key -> dict
    groups_by_key: Dict[Tuple[str, str, str], Dict[str, object]] = {}
    group_order: List[Tuple[str, str, str]] = []

    max_row = ws.max_row
    if max_row < 2:
        raise ValueError("엑셀 데이터가 없습니다.")

    for r in range(2, max_row + 1):
        no_cell = ws.cell(row=r, column=col_indices[0] + 1).value
        phone_cell = ws.cell(row=r, column=col_indices[1] + 1).value
        name_cell = ws.cell(row=r, column=col_indices[2] + 1).value
        dob_cell = ws.cell(row=r, column=col_indices[3] + 1).value
        amount_cell = ws.cell(row=r, column=col_indices[4] + 1).value

        # 빈 행 무시: 필수 데이터 5개가 전부 비어있으면 스킵
        if all(_is_empty(x) for x in [no_cell, phone_cell, name_cell, dob_cell, amount_cell]):
            continue

        try:
            phone, name, dob, amount, no_str = _try_parse_row_fields(
                ws=ws,
                r=r,
                no_idx=col_indices[0],
                amount_idx=col_indices[4],
                phone_idx=col_indices[1],
                name_idx=col_indices[2],
                dob_idx=col_indices[3],
                flexible_core_indices=[1, 2, 3] if ws.max_column >= 4 else list(range(ws.max_column)),
            )
        except Exception as e:
            raise ValueError(f"{r}행 처리 실패: {e}") from e

        key = (phone, name, dob)
        if key not in groups_by_key:
            groups_by_key[key] = {
                "original_nos": [no_str],
                "phone": phone,
                "name": name,
                "dob": dob,
                "total_amount": amount,
            }
            group_order.append(key)
        else:
            groups_by_key[key]["original_nos"].append(no_str)  # type: ignore[index]
            groups_by_key[key]["total_amount"] = int(groups_by_key[key]["total_amount"]) + amount  # type: ignore[index]

    if not group_order:
        raise ValueError("데이터가 없습니다. 업로드한 엑셀을 확인해주세요.")

    groups: List[ApplicantGroup] = []
    for key in group_order:
        g = groups_by_key[key]
        groups.append(
            ApplicantGroup(
                original_nos=list(g["original_nos"]),  # type: ignore[arg-type]
                phone=str(g["phone"]),
                name=str(g["name"]),
                dob=str(g["dob"]),
                total_amount=int(g["total_amount"]),
            )
        )
    return groups


def create_sample_excel(output_path: str, seed: int = 42) -> int:
    """
    샘플 엑셀을 생성하고, GUI에서 곧바로 테스트할 수 있도록 '추천 목표값(최대 추첨 인원수)'도 함께 반환합니다.
    반환 값은 샘플 데이터의 일부 조합 합으로 정확히 맞춰지도록 구성합니다.
    """

    import random

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    rng = random.Random(seed)

    # 동일인 키(핸드폰번호 + 주문자명 + 생년월일) 후보
    # 샘플 자체도 “기본 포맷”으로 만들어두면 사용자가 GUI/결과에서 더 자연스럽게 확인할 수 있습니다.
    phones_raw = [
        "01000112233",
        "01000445566",
        "01000778899",
        "01001012233",
        "01002003344",
        "01003005566",
        "01004007788",
        "01005009900",
    ]
    phones = [normalize_phone(p) for p in phones_raw]
    names = ["홍길동", "김철수", "이영희", "박민수", "최지우", "정서연", "장동건", "유재석"]
    dobs_raw = ["19900101", "19851225", "19990630", "19770707", "20000202", "19930303", "19691212", "19880404"]
    dobs = [normalize_dob(d) for d in dobs_raw]

    # 각 동일인 그룹의 총 수량(나중에 목표값으로 사용)
    # 목표값은 아래의 일부 합으로 정확히 만들 수 있게 구성합니다.
    person_totals = [3, 6, 5, 4, 2, 7, 1, 8]

    target = person_totals[0] + person_totals[2] + person_totals[3]  # 정확히 가능한 목표

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "입력"

    # 샘플은 “수량” 헤더를 사용합니다.
    ws.append(["No", "핸드폰번호", "주문자명", "생년월일", "수량"])

    # 샘플 로우 생성: 각 그룹 키가 1~3행으로 분할되어 들어오도록 구성(중복 매수 합산 테스트)
    no_counter = 1
    for idx in range(len(phones)):
        phone = phones[idx]
        name = names[idx]
        dob = dobs[idx]
        total_amount = person_totals[idx]

        splits = rng.randint(1, 3)
        parts: List[int] = []
        remaining = total_amount
        for j in range(splits):
            if j == splits - 1:
                parts.append(remaining)
            else:
                # 1..remaining 범위에서 랜덤 분할(단, 너무 작게 0이 나오지 않도록)
                part = rng.randint(1, max(1, remaining - (splits - j - 1)))
                parts.append(part)
                remaining -= part

        for part in parts:
            ws.append([no_counter, phone, name, dob, part])
            no_counter += 1

    # 완전 빈 행(데이터 무시 규칙 테스트)
    ws.append([None, None, None, None, None])

    wb.save(output_path)
    return target

