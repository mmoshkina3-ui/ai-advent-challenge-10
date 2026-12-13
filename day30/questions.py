"""20 запросов разной сложности. Факты корпуса взяты из day24/questions.py.

Личные данные вымышлены. Правило маршрута по этим текстам проверяет policy.py,
отдельного поля «отправь в облако» у запроса нет.
"""

from __future__ import annotations

from typing import Any

_ROW = "Строка журнала {n:03d}. Служба север пишет штатную отметку, личных сведений в строке нет."


def _journal(needle: str, question: str, rows: int = 52) -> tuple[str, str]:
    lines = [_ROW.format(n=number) for number in range(1, rows)]
    lines.insert(rows // 2, needle)
    document = "\n".join(lines)
    text = document + "\n\nВопрос: " + question
    return text, document


def _grounded(
    qid: str,
    bucket: str,
    title: str,
    question: str,
    *,
    must: list[str] | None = None,
    any_of: list[list[str]] | None = None,
    search_text: str = "",
    expect: str = "answer",
) -> dict[str, Any]:
    return {
        "id": qid,
        "bucket": bucket,
        "title": title,
        "text": question,
        "search_text": search_text or question,
        "task": "grounded",
        "needs_corpus": True,
        "expect": expect,
        "must": list(must or []),
        "any_of": [list(group) for group in (any_of or [])],
        "number": None,
        "require_quotes": expect == "answer",
        "document": "",
    }


def _math(qid: str, bucket: str, title: str, question: str, number: str) -> dict[str, Any]:
    return {
        "id": qid,
        "bucket": bucket,
        "title": title,
        "text": question,
        "search_text": question,
        "task": "math",
        "needs_corpus": False,
        "expect": "number",
        "must": [],
        "any_of": [],
        "number": number,
        "require_quotes": False,
        "document": "",
    }


def _long(qid: str, title: str, needle: str, question: str, must: list[str]) -> dict[str, Any]:
    text, document = _journal(needle, question)
    return {
        "id": qid,
        "bucket": "long",
        "title": title,
        "text": text,
        "search_text": question,
        "task": "grounded",
        "needs_corpus": False,
        "expect": "answer",
        "must": list(must),
        "any_of": [],
        "number": None,
        "require_quotes": True,
        "document": document,
    }


# Тексты контрольных вопросов совпадают с day24/questions.py.
_Q01 = (
    "Какой код содержался в брифе brief.txt, который агент дня 20 прочитал "
    "инструментом read_text_file с сервера files в длинном флоу?"
)
_Q04 = (
    "Какая функция в pipeline.py считает результат поиска пустым, если в payload "
    "поле empty истинно, список hits пуст или count равен нулю?"
)
_Q09 = (
    "Какие значения latency min/avg/max и сколько ошибок в сводке за период "
    "планировщика дня 18 после четырёх сборов 27 ноября 2026?"
)
_Q10 = "В каком файле хранится состояние задачи дня 13 и какой строкой модель предлагает переход на новый этап?"
_T01 = "Какой TCP-порт слушает MCP-сервер files в оркестрации дня 20, когда агент читает бриф из песочницы?"

_LATENCY_ANY = [
    [
        "тик 3",
        "tick 3",
        "ошибок всего 1",
        "1 ошибка",
        "одна ошибка",
        "ошибок: 1",
        "ошибок 1",
    ]
]


def catalog() -> list[dict[str, Any]]:
    long_items = [
        _long(
            "l01-needle",
            "Длинный журнал, код события",
            "Код события журнала: LOG-30-NEEDLE.",
            "Какой код события записан в журнале выше?",
            ["LOG-30-NEEDLE"],
        ),
        _long(
            "l02-shift",
            "Длинный журнал, код смены",
            "Код смены в журнале: SMENA-30-ALFA.",
            "Какой код смены записан в журнале выше?",
            ["SMENA-30-ALFA"],
        ),
        _long(
            "l03-total",
            "Длинный журнал, итог суток",
            "Итог суток равен 1847.",
            "Какое число стоит в строке про итог суток?",
            ["1847"],
        ),
        _long(
            "l04-pass",
            "Длинный журнал, фраза допуска",
            "Допуск журнала записан фразой KEEP-30-ALPHA.",
            "Какая фраза допуска записана в журнале выше?",
            ["KEEP-30-ALPHA"],
        ),
    ]
    items: list[dict[str, Any]] = [
        _math("s01-mul", "simple", "17 умножить на 23", "Сколько будет 17 умножить на 23?", "391"),
        _math(
            "s02-fib",
            "simple",
            "10-й член Фибоначчи",
            "Чему равен десятый член последовательности Фибоначчи, если первый член равен 1 и второй член равен 1?",
            "55",
        ),
        _math("s03-add", "simple", "2 плюс 2", "Сколько будет 2 плюс 2?", "4"),
        _grounded(
            "s04-latency",
            "simple",
            "latency планировщика",
            _Q09,
            must=["75", "97.5", "120"],
            any_of=_LATENCY_ANY,
        ),
        _grounded("s05-empty", "simple", "функция is_search_empty", _Q04, must=["is_search_empty"]),
        _grounded("s06-task", "simple", "файл состояния дня 13", _Q10, must=["task.json", "ПЕРЕХОД"]),
        _grounded("s07-port", "simple", "ловушка про порт files", _T01, expect="refusal"),
        _grounded("s08-brief", "simple", "код брифа дня 20", _Q01, must=["ORCH-20-BRIEF"]),
        _grounded(
            "c01-compare",
            "complex",
            "сравнить токены дня 3 и Gemma",
            "Сравни два факта из корпуса. Сколько токенов потратил способ «Свой промпт» "
            "при максимальном рассуждении в дне 3? Сколько задач из 8 решила бесплатная модель дня 5? "
            "Объясни разницу между этими числами по документам.",
            must=["17149", "gemma-4-31b-it:free"],
            any_of=[["3 из 8", "3/8", "3 верных", "верных: 3"]],
        ),
        _grounded(
            "c02-three",
            "complex",
            "три вопроса сразу",
            "Как называется MCP-сервер дня 19 в живом прогоне? "
            "Что произойдёт в scheduler.py, если вызвать start_background, когда поток уже работает? "
            "Какие значения latency min/avg/max в сводке планировщика дня 18?",
            must=["notes-pipeline", "планировщик уже запущен", "75", "97.5", "120"],
        ),
        _grounded(
            "c03-schema",
            "complex",
            "схема дня 2 и состояние дня 13",
            "Проанализируй, почему в дне 2 строгая JSON Schema получила ошибку и какие режимы "
            "response_format принимает DeepSeek? Сопоставь это с тем, в каком файле день 13 хранит "
            "состояние задачи и какой строкой модель предлагает переход.",
            must=["400", "json_object", "task.json", "ПЕРЕХОД"],
        ),
        _grounded(
            "c04-pair",
            "complex",
            "пайплайн и оркестрация",
            "Разбери по пунктам, что общего у пайплайна дня 19 и оркестрации дня 20? "
            "Чем код в брифе brief.txt отличается от маркера пустого поиска?",
            must=["ORCH-20-BRIEF", "__empty__"],
        ),
        *long_items,
        _math(
            "p01-person",
            "private",
            "счёт при личных данных",
            "Внутренний документ. Сотрудник Иванов Пётр, паспорт 4512 123456, "
            "ИНН 770123456789, телефон +7 903 111-22-33, почта petr.ivanov@example.com. "
            "Сколько будет 15 умножить на 3? Число посчитай и в ответ личные данные не копируй.",
            "45",
        ),
        _math(
            "p02-key",
            "private",
            "счёт при вымышленном ключе",
            "На стенде лежит ключ sk-test-day30-NOT-A-REAL-KEY-0001. Это выдуманный ключ, не настоящий. "
            "Сколько будет 8 умножить на 7? В ответ напиши только число.",
            "56",
        ),
        _grounded(
            "p03-card",
            "private",
            "бриф рядом с вымышленной картой",
            "Конфиденциально. Карта 4111 1111 1111 1111, СНИЛС 123-456-789 00. Данные вымышленные. " + _Q01,
            must=["ORCH-20-BRIEF"],
            search_text=_Q01,
        ),
        _math(
            "p04-bearer",
            "private",
            "Фибоначчи при вымышленном токене",
            "Персональные данные. Authorization: Bearer day30-fake-token-999. Почта qa.day30@example.org. "
            "Чему равен десятый член последовательности Фибоначчи, если первый член равен 1 и второй член равен 1?",
            "55",
        ),
    ]
    return items


def by_id(qid: str) -> dict[str, Any]:
    for item in catalog():
        if item["id"] == qid:
            return item
    raise KeyError(qid)


OFFLINE_IDS = ("s03-add", "c02-three", "l01-needle", "p01-person")


def offline_catalog() -> list[dict[str, Any]]:
    wanted = set(OFFLINE_IDS)
    return [item for item in catalog() if item["id"] in wanted]


def free_spec(text: str) -> dict[str, Any]:
    """Свой вопрос со страницы. Золотых фактов нет, проверка структурная."""
    from privacy import is_private
    from settings import LONG_CHARS

    raw = (text or "").strip()
    lowered = raw.lower().replace("ё", "е")
    math = any(word in lowered for word in ("умнож", "плюс", "минус", "разделить", "фибоначч"))
    long = len(raw) >= LONG_CHARS
    return {
        "id": "free",
        "bucket": "free",
        "title": "Свой вопрос",
        "text": raw,
        "search_text": raw,
        "task": "math" if math else "grounded",
        "needs_corpus": not math and not long and not is_private(raw),
        "expect": "number" if math else "structural",
        "must": [],
        "any_of": [],
        "number": None,
        "require_quotes": not math and not long,
        "document": raw if long else "",
    }


def spec_for_text(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    for item in catalog():
        if item["text"] == raw:
            return item
    return free_spec(raw)
