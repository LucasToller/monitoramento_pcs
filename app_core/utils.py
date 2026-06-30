import re
import unicodedata
from datetime import datetime
from urllib.parse import quote

from flask import Response, url_for

_SEARCH_WHITESPACE_RE = re.compile(r"\s+")


def normalize_search_text(value) -> str:
    """Normaliza texto de busca sem alterar o valor exibido ao usuário.

    Remove acentos, ignora diferenças entre maiúsculas/minúsculas e reduz
    sequências de espaços. A mesma regra é usada no Python e registrada no
    SQLite para manter as buscas consistentes em todas as telas.
    """
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return _SEARCH_WHITESPACE_RE.sub(" ", text).strip().casefold()


def search_terms(value) -> list[str]:
    return [term for term in normalize_search_text(value).split(" ") if term]


def matches_search_text(value, query) -> bool:
    terms = search_terms(query)
    if not terms:
        return True
    searchable = normalize_search_text(value)
    return all(term in searchable for term in terms)


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def download_response(data: bytes, filename: str, mimetype: str):
    response = Response(data, mimetype=mimetype)
    response.headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(filename)}"
    return response


def safe_return_to(value: str | None, fallback_endpoint: str) -> str:
    """Aceita somente caminhos internos para retorno de navegação."""
    target = (value or "").strip()
    if target.startswith("/") and not target.startswith("//"):
        return target
    return url_for(fallback_endpoint)