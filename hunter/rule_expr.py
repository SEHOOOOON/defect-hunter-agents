"""규칙 카드의 '식'을 계산하는 범용 검사기(v3 2단계, D-171).

식 한 장: {"언제": 참거짓 식(선택), "대상": 목록 식(선택, 각 항목이 i), "기대": 참거짓 식, "값": 보여 줄 실제 값 식(선택)}
- 식에 쓰는 낱말(장비·처리중·화면_배지 …)은 어댑터가 상태에서 만들어 줍니다. 낱말마다 '어디서 보나'(내부/화면/API)가 붙어,
  보는 방식(D-165)에서 못 보는 낱말을 쓰는 카드는 '이 방식에서 판정 못 함'이 됩니다.
- 안전: 식은 파이썬 식의 작은 부분만 허용합니다(밑줄로 시작하는 이름·속성 금지, 허용한 함수만). 카드는 AI 초안이라 그대로 실행하지 않습니다.
"""
from __future__ import annotations

import ast
import re

FUNCS = {"len": len, "all": all, "any": any, "set": set, "sorted": sorted, "min": min, "max": max, "sum": sum, "abs": abs,
         "round": round, "next": next, "zip": zip, "list": list, "int": int, "str": str, "isinstance": isinstance,
         "dict": dict, "tuple": tuple, "range": lambda *a: range(*a) if max(map(abs, a)) <= 10**5 else range(0), "bool": bool,
         "float": float,
         "찾기": lambda pat, s: (lambda m: list(m.groups()) if m else None)(re.search(pat, str(s))),   # 글에서 정규식 묶음 뽑기(없으면 None)
         "받침": lambda s: (ord(str(s)[-1]) - 44032) % 28 if str(s) and "가" <= str(s)[-1] <= "힣" else 0}   # 마지막 글자의 받침 번호(0 없음, 8 ㄹ)
_OK = (ast.Expression, ast.BoolOp, ast.BinOp, ast.UnaryOp, ast.Compare, ast.IfExp, ast.Call, ast.Constant, ast.Name, ast.Load,
       ast.Subscript, ast.Slice, ast.Attribute, ast.List, ast.Tuple, ast.Set, ast.Dict, ast.ListComp, ast.SetComp, ast.GeneratorExp,
       ast.DictComp, ast.comprehension, ast.Store, ast.And, ast.Or, ast.Not, ast.USub, ast.Add, ast.Sub, ast.Mult, ast.Div,
       ast.FloorDiv, ast.Mod, ast.BitAnd, ast.BitOr, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn,
       ast.Is, ast.IsNot, ast.keyword)
# 2026-12-19 검증(발견 6): '밑줄 속성만 금지'로는 gi_frame·f_back 같은 밑줄 없는 속성으로 실행 틀을 거슬러 os까지 닿았음 → 허용 목록으로
ATTRS = {"get", "items", "keys", "values", "startswith", "endswith", "split", "strip", "lower", "upper", "count", "index",
         "join", "replace", "zfill", "isdigit", "isalpha", "isascii", "find"}
MAX_CONST = 10**6          # 큰 수로 글·목록을 부풀리는 것('a' * 4000000000) 막기
_NESTED = re.compile(r"\([^()]*[+*][^()]*\)[+*{]")   # (a+)+ 같은 겹친 반복: 정규식이 몇 시간씩 멈출 수 있음


def compile_expr(src: str):
    """(코드, 쓴 낱말 집합). 허용하지 않은 모양이면 ValueError."""
    tree = ast.parse(src, mode="eval")
    for n in ast.walk(tree):
        if not isinstance(n, _OK):
            raise ValueError(f"허용하지 않은 식 모양: {type(n).__name__}")
        if isinstance(n, ast.Name) and n.id.startswith("_"):
            raise ValueError("밑줄 이름")
        if isinstance(n, ast.Attribute) and not (isinstance(n.value, ast.Name) and n.value.id == "전" and not n.attr.startswith("_")) \
                and n.attr not in ATTRS:
            raise ValueError(f"허용하지 않은 속성 {n.attr}")
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool) and abs(n.value) > MAX_CONST:
            raise ValueError("너무 큰 수")
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and _NESTED.search(n.value):
            raise ValueError("겹친 반복 정규식")
    bound = {t.id for c in ast.walk(tree) if isinstance(c, ast.comprehension) for t in ast.walk(c.target) if isinstance(t, ast.Name)}
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - bound - set(FUNCS) - {"i", "전"}
    names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "전"}
    return compile(tree, "<식>", "eval"), names


class Card:
    def __init__(self, rule_id: str, spec: dict):
        self.id, self.spec = rule_id, spec
        self.code = {k: compile_expr(str(spec[k])) for k in ("언제", "대상", "기대", "값") if spec.get(k) not in (None, "")}
        self.names = set().union(*(n for _, n in self.code.values()))

    def _ev(self, k, env):
        # 낱말을 전역으로 넘김: 따로 넘기면 [… for …] 안쪽에서 낱말이 안 보임
        return eval(self.code[k][0], {"__builtins__": {}, **env})  # noqa: S307 — 위 compile_expr가 허용한 모양만

    def check(self, env: dict) -> list[tuple]:
        """위반 목록 [(rule_id, i, 기대 식, 실제 값)]. env에 없는 낱말을 쓰면 KeyError 대신 '판정 못 함'은 부르는 쪽이 names로 거름."""
        env = {**FUNCS, **env}
        if "언제" in self.code and not self._ev("언제", env):
            return []
        targets = list(self._ev("대상", env)) if "대상" in self.code else [None]
        self.fired = getattr(self, "fired", 0) + bool(targets)   # 검사가 실제로 돈 단계 수(12-20 D-182: 못 잡은 까닭이 '상황이 안 생김'인지 '돌았는데 통과'인지 가리려고)
        out = []
        for i in targets:
            e = {**env, "i": i}
            if not self._ev("기대", e):
                out.append((self.id, i, self.spec["기대"], self._ev("값", e) if "값" in self.code else None))
        return out


class Shared:
    """공통 식(여러 카드가 쓰는 이름 붙인 식, 식.yaml의 '공통'). 앞에서부터 계산해 낱말처럼 씀."""
    def __init__(self, specs: dict):
        self.items = [(k, *compile_expr(str(v))) for k, v in (specs or {}).items()]
        self.uses = {}
        for k, _, ns in self.items:
            self.uses[k] = set().union(*[self.uses.get(n, {n}) for n in ns]) if ns else set()

    def expand(self, names: set) -> set:
        return set().union(*[self.uses.get(n, {n}) for n in names]) if names else set()

    def fill(self, env: dict, errs: list) -> dict:
        env = dict(env)
        for k, code, ns in self.items:
            if not ns <= set(env) | set(FUNCS):
                continue
            try:
                env[k] = eval(code, {"__builtins__": {}, **FUNCS, **env})  # noqa: S307
            except Exception as e:  # noqa: BLE001
                errs.append((k, f"{type(e).__name__}: {str(e)[:80]}"))
        return env


def load(specs: dict) -> tuple[list[Card], dict]:
    """(카드 목록, {rule_id: 읽기 실패 사유}). specs의 '공통'은 카드가 아니라 공통 식."""
    cards, bad = [], {}
    specs = dict(specs)
    try:
        shared = Shared(specs.pop("공통", None))
    except (SyntaxError, ValueError) as e:
        shared, bad["공통"] = Shared({}), str(e)[:120]
    for rid, spec in specs.items():
        try:
            c = Card(rid, spec)
            c.names = shared.expand(c.names)
            c.shared = shared
            cards.append(c)
        except (SyntaxError, ValueError) as e:
            bad[rid] = str(e)[:120]
    return cards, bad


def evaluate(cards: list[Card], env: dict, views: dict, allowed: set) -> tuple[list[tuple], set, list]:
    """(위반, 이 방식에서 못 보는 카드, 계산 오류). views = {낱말: 내부|화면|API}, allowed = 이 방식에서 보는 곳."""
    from types import SimpleNamespace
    viol, blind, errs = [], set(), []
    seen = lambda k: views.get(k) in allowed or views.get(k) == "동작"   # 동작 이름·인자는 어느 방식에서나 앎
    before = env.get("전") or {}
    env = {k: v for k, v in env.items() if seen(k)}
    env["전"] = SimpleNamespace(**{k: v for k, v in before.items() if seen(k)})
    if cards and getattr(cards[0], "shared", None):
        env = cards[0].shared.fill(env, errs)
    for c in cards:
        if not all(seen(n) for n in c.names):
            blind.add(c.id)
            continue
        try:
            viol += c.check(env)
        except Exception as e:  # noqa: BLE001 — 식 하나가 틀려도 나머지는 계속
            errs.append((c.id, f"{type(e).__name__}: {str(e)[:80]}"))
    return viol, blind, errs
