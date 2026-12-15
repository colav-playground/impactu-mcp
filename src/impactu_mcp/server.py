"""ImpactU MCP server: read-only tools over the public ImpactU API (Colav, Universidad de Antioquia).

Run locally:   impactu-mcp            (streamable HTTP on http://127.0.0.1:8000/mcp)
Environment:   see README.md (IMPACTU_API_BASE, MCP_PUBLIC_HOSTS, HOST, PORT, ...)
"""
import contextlib
import os
import re
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from . import compact as C
from . import landing
from .api import API_BASE, ApiError, ImpactUClient, seg

__version__ = "0.1.0"

AFF_TYPES = ("institution", "faculty", "department", "group")
EntityType = Literal["person", "institution", "faculty", "department", "group", "source"]
Sort = Literal["citations_desc", "citations_asc", "year_desc", "year_asc", "alphabetical_asc", "alphabetical_desc"]

INDICATORS = {
    "affiliation": [
        "faculties_by_product_type", "departments_by_product_type", "research_groups_by_product_type",
        "citations_by_faculty", "citations_by_department", "citations_by_research_group",
        "apc_expenses_by_faculty", "apc_expenses_by_department", "apc_expenses_by_group",
        "h_index_by_faculty", "h_index_by_department", "h_index_by_research_group",
        "annual_evolution_by_impactu_classification", "annual_citation_count", "annual_articles_open_access",
        "annual_articles_by_top_publishers", "annual_apc_expenses", "most_used_title_words", "articles_by_publisher",
        "products_by_subject", "articles_by_access_route", "active_authors_by_sex", "active_authors_by_age_range",
        "articles_by_scienti_category", "articles_by_scimago_quartile", "articles_by_publishing_institution",
        "products_by_database", "coauthorship_by_country_map", "coauthorship_by_colombian_department_map",
        "institutional_coauthorship_network",
    ],
    "person": [
        "annual_evolution_by_impactu_classification", "annual_citation_count", "annual_apc_expenses",
        "annual_articles_open_access", "annual_articles_by_top_publishers", "most_used_title_words",
        "articles_by_publisher", "products_by_subject", "products_by_database", "articles_by_access_route",
        "articles_by_scienti_category", "articles_by_scimago_quartile", "articles_by_publishing_institution",
        "coauthorship_by_country_map", "coauthorship_by_colombian_department_map", "author_coauthorship_network",
    ],
    "source": ["annual_scimago_quartile"],
}

INSTRUCTIONS = """\
ImpactU (https://impactu.colav.co) is Colombia's open research information system, built by Colav at the
Universidad de Antioquia. It merges OpenAlex, Minciencias' Scienti/CvLAC/GrupLAC, Google Scholar, Scimago,
Publindex, DOAJ, institutional repositories and HR files: about 2.9 million research products, 1.5 million
people, 55,000 institutions and 7,600 research groups.

How to use these tools:
- Resolve names to ids first with `autocomplete` (people, institutions, faculties, departments, groups,
  journals). Ids: person `0000177733` (Scienti/CvLAC code) or an OpenAlex author id; institution = ROR id
  (`03bp5hc83` is Universidad de Antioquia); faculty `03bp5hc83_20`; department `03bp5hc83_2_21620003_3154`;
  group `COL0008423`; journal = 24-hex id. A product's id is the first external id it has in this order: DOI
  (`10.1103/physrevd.103.095032`), OpenAlex (`W...`), ScienTI (`0000177733-153`, COD_RH-COD_PROD), Minciencias,
  DSpace handle (`10495/1234`), DSpace OAI, ISBN (books), Google Scholar, else the internal 24-hex id. Pass it as
  the tools return it, slashes included. A few ids are shared by several products (one DOI by up to 147);
  `find_product_by_doi` lists all products with a DOI.
- For counts and distributions use `get_indicator` (computed by the API) or the `total` of a list with
  page_size=1, instead of paging through products.
- Lists are paged (page_size up to 25). Products show the first authors only; use `get_product_authors`
  for the full author list (some physics papers have thousands of authors).
- Many values come per data source (citations: openalex, scholar). Say which source a number comes from.
  Empty fields mean "not recorded in ImpactU", not "does not exist".
- Valid filter values (product types, countries, rankings) come from `get_filter_options`.
- Journals: `search_sources` filters by open access (diamond = no APC), Scimago quartile, APC, subject category
  and minimum Scimago h-index. ImpactU calls a journal diamond also when it only lacks APC data; only journals
  with in_doaj=true have vetted APC terms, so say which ones are DOAJ-listed.
- Filter products by subject with `topics`: OpenAlex domains/N, fields/N, subfields/N or topics TN (e.g.
  `fields/31` Physics and Astronomy). `get_filter_options` lists the tree with ids, names and counts.
"""

client = ImpactUClient()


@contextlib.asynccontextmanager
async def lifespan(server):
    try:
        yield {}
    finally:
        await client.close()


mcp = MCPServer(
    name="ImpactU",
    title="ImpactU – Colombian research data",
    description="Search Colombian research products, researchers, institutions, groups and journals in ImpactU.",
    instructions=INSTRUCTIONS,
    website_url="https://impactu.colav.co",
    version=__version__,
    lifespan=lifespan,
)

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True)


def tool(title):
    """Register a read-only tool. Claude's connector directory requires a title on every tool."""
    return mcp.tool(title=title, annotations=READ_ONLY.model_copy(update={"title": title}))


PageSize = Annotated[int, Field(ge=1, le=25, description="Results per page (1-25).")]
Page = Annotated[int, Field(ge=1, le=10000, description="Page number, from 1.")]
Years = Annotated[str | None, Field(description="Year range 'MIN,MAX', e.g. '2020,2025'; one year: '2024,2024'.")]
ProductTypes = Annotated[str | None, Field(description="Comma-separated product types as given by get_filter_options, e.g. 'impactu_Artículo de revista'.")]
OpenAccess = Annotated[str | None, Field(description="Open-access status, comma-separated: gold, diamond, green, hybrid, bronze, closed.")]
Countries = Annotated[str | None, Field(description="Co-author country codes, comma-separated, e.g. 'CO,US'.")]
AuthorsCount = Annotated[str | None, Field(description="Number of authors: '5' exact, '-100' up to 100, '101-' 101 or more, '5-8' range.")]
GroupsRanking = Annotated[str | None, Field(description="Minciencias group category, comma-separated: A1, A, B, C, Reconocido.")]
Topics = Annotated[str | None, Field(description=(
    "OpenAlex subject, comma-separated (OR'ed): a domain 'domains/2', field 'fields/33', subfield 'subfields/3304' or topic "
    "'T14483' (full https://openalex.org/... URLs also work). A level includes everything below it. Find ids and names "
    "with get_filter_options."))]
TopicLevel = Literal["domain", "field", "subfield", "topic"]
TOPIC_LEVELS = ("domain", "field", "subfield", "topic")
SOURCE_SCAN_LIMIT = 3000
_api_h_index_range = None  # whether /search/sources honours h_index_range; probed once


async def api_has_h_index_range():
    """Older deployments ignore h_index_range; an impossible minimum returns 0 matches only where it is applied."""
    global _api_h_index_range
    if _api_h_index_range is None:
        try:
            d = await client.get("/search/sources", {"h_index_range": "100000", "max": 1, "page": 1})
            _api_h_index_range = (d.get("meta") or {}).get("count") == 0
        except ApiError:
            return False
    return _api_h_index_range


async def call(path, params=None):
    try:
        return await client.get(path, params)
    except ApiError as e:
        raise ToolError(str(e))


def topic_urls(topics):
    """Accept 'T14483', 'fields/33' or full OpenAlex URLs; the API wants the full URLs."""
    if not topics:
        return None
    out = []
    for t in (x.strip() for x in topics.split(",")):
        t = re.sub(r"^(https?://)?(www\.)?openalex\.org/", "", t).strip("/")
        if not re.fullmatch(r"(domains|fields|subfields)/\d+|[Tt]\d+", t):
            raise ToolError(f"Unknown topic '{t}'. Use domains/N, fields/N, subfields/N or TN (see get_filter_options).")
        out.append("https://openalex.org/" + (t.upper() if t[0] in "Tt" else t))
    return ",".join(out)


def product_filters(years, product_types, open_access, countries, authors_count, groups_ranking=None, topics=None):
    return {"years": years, "product_types": product_types, "status": open_access, "countries": countries,
            "authors_count": authors_count, "groups_ranking": groups_ranking, "topics": topic_urls(topics)}


def topic_rows(tree, level, max_options):
    """Flatten the API's domain > field > subfield > topic tree down to `level`, largest first within each parent."""
    depth = TOPIC_LEVELS.index(level)
    rows = []

    def walk(nodes, d, parent):
        for n in sorted((n for n in nodes if isinstance(n, dict)), key=lambda n: -(n.get("count") or 0)):
            rows.append({"level": TOPIC_LEVELS[d], "value": str(n.get("value", "")).replace("https://openalex.org/", ""),
                         "title": n.get("title"), "count": n.get("count"), **({"parent": parent} if parent else {})})
            if d < depth:
                walk(n.get("children") or [], d + 1, rows[-1]["value"])

    walk(tree, 0, None)
    return rows[:max_options] + ([{"_truncated": f"{len(rows) - max_options} more; filter with topics or lower topic_level"}]
                                 if len(rows) > max_options else [])


def products_path(entity_type, entity_id):
    if entity_type == "person":
        return f"/person/{seg(entity_id)}/research/products"
    if entity_type == "source":
        return f"/source/{seg(entity_id)}/products"
    return f"/affiliation/{entity_type}/{seg(entity_id)}/research/products"


def product_page(d, page, size, max_authors):
    return {**C.page_meta(d.get("meta"), page, size),
            "products": [C.product(w, max_authors=max_authors) for w in d.get("data") or [] if isinstance(w, dict)]}


@tool("Search products")
async def search_products(
    query: Annotated[str | None, Field(description=(
        "Words to search in titles and content (MongoDB text search; words are stemmed). Words separated by spaces are "
        "OR'ed; wrap each required word or exact phrase in double quotes to AND them; prefix a word with - to exclude it: "
        '`"dark matter" "neutrino" -axion`. AND, OR and NOT are not operators (they are searched as words: slow and wrong); '
        "+, &&, ||, * and parentheses are ignored. Leave empty to list with filters only."))] = None,
    years: Years = None,
    product_types: ProductTypes = None,
    open_access: OpenAccess = None,
    countries: Countries = None,
    authors_count: AuthorsCount = None,
    groups_ranking: GroupsRanking = None,
    topics: Topics = None,
    sort: Sort = "citations_desc",
    page: Page = 1,
    page_size: PageSize = 10,
    max_authors: Annotated[int, Field(ge=0, le=20, description="Authors shown per product.")] = 3,
) -> dict:
    """Search all research products in ImpactU (articles, books, chapters, theses, software, ...) by keywords and filters.
    Returns the total number of matches and one page of compact records. Query syntax: spaces = OR, "quoted" terms =
    AND (and exact phrases), -word = NOT; never write AND/OR/NOT."""
    params = {"keywords": query, "max": page_size, "page": page, "sort": sort, "view": "summary",
              **product_filters(years, product_types, open_access, countries, authors_count, groups_ranking, topics)}
    return product_page(await call("/search/works", params), page, page_size, max_authors)


@tool("List products of an entity")
async def list_products(
    entity_type: Annotated[EntityType, Field(description="Whose products: person, institution, faculty, department, group or source (journal).")],
    entity_id: Annotated[str, Field(description="Id of that person, affiliation or journal (use autocomplete to find it).")],
    years: Years = None,
    product_types: ProductTypes = None,
    open_access: OpenAccess = None,
    countries: Countries = None,
    authors_count: AuthorsCount = None,
    topics: Topics = None,
    sort: Sort = "citations_desc",
    page: Page = 1,
    page_size: PageSize = 10,
    max_authors: Annotated[int, Field(ge=0, le=20, description="Authors shown per product.")] = 3,
) -> dict:
    """List the research products of one researcher, institution, faculty, department, research group or journal,
    with filters. `total` gives the number of matching products."""
    params = {"max": page_size, "page": page, "sort": sort, "view": "summary",
              **product_filters(years, product_types, open_access, countries, authors_count, topics=topics)}
    return product_page(await call(products_path(entity_type, entity_id), params), page, page_size, max_authors)


@tool("Get product")
async def get_product(
    product_id: Annotated[str, Field(description="ImpactU product id, as returned by the search and list tools (usually the DOI, e.g. 10.1103/physrevd.103.095032).")],
    max_authors: Annotated[int, Field(ge=0, le=100, description="Authors to include, in byline order.")] = 20,
) -> dict:
    """Get one research product: title, year, type per source, journal and its Scimago quartile that year,
    citations, open access, abstract, external ids (DOI, OpenAlex, Scienti), groups and first authors."""
    d = await call(f"/work/{seg(product_id, keep_slash=True)}", {"view": "full" if max_authors > 10 else "summary"})
    return C.product_detail(d.get("data") or {}, max_authors=max_authors)


@tool("Find product by DOI")
async def find_product_by_doi(
    doi: Annotated[str, Field(description="DOI, with or without https://doi.org/, e.g. 10.1103/PhysRevD.103.095032.")],
) -> dict:
    """Find the ImpactU product(s) with a DOI (several when duplicates share it; at most 5 are listed)."""
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi.strip(), flags=re.I)
    # An unknown DOI answers 200 with no data; a 404 means the route is missing and must surface as an error.
    d = await call("/work", {"doi": "https://doi.org/" + doi, "view": "summary", "max": 5, "page": 1})
    items = [w for w in d.get("data") or [] if isinstance(w, dict)]
    found = (d.get("meta") or {}).get("count", len(items))
    return {"doi": doi, "found": found, "products": [C.product(w, max_authors=5) for w in items]}


@tool("Get product authors")
async def get_product_authors(
    product_id: Annotated[str, Field(description="ImpactU product id, as returned by the search and list tools (usually the DOI).")],
    offset: Annotated[int, Field(ge=0, description="First author to return (0 = first in the byline).")] = 0,
    limit: Annotated[int, Field(ge=1, le=200, description="Number of authors to return.")] = 50,
    only_colombian: Annotated[bool, Field(description="Keep only authors with an affiliation in Colombia or a Scienti id.")] = False,
) -> dict:
    """Full author list of a product in byline order, with ids and affiliations (products in lists show only the first authors)."""
    d = await call(f"/work/{seg(product_id, keep_slash=True)}/authors", {"view": "full"})
    authors = [a for a in d.get("data") or [] if isinstance(a, dict)]
    if only_colombian:
        def colombian(a):
            if any(x.get("source") in ("scienti", "minciencias") for x in a.get("external_ids") or [] if isinstance(x, dict)):
                return True
            return "CO" in (a.get("countries") or [])
        authors = [a for a in authors if colombian(a)]
    part = authors[offset: offset + limit]
    return {"total": len(authors), "offset": offset, "returned": len(part),
            "authors": [{"position": offset + i + 1, **C.author(a, max_affiliations=4)} for i, a in enumerate(part)]}


@tool("Find ids by name")
async def autocomplete(
    kind: Annotated[Literal["person", "institution", "faculty", "department", "group", "source"], Field(description="What to look up.")],
    text: Annotated[str, Field(min_length=2, description="Part of the name, e.g. 'diego restrepo', 'antioquia', 'fenomenologia'.")],
) -> dict:
    """Find ids by name: people, institutions, faculties, departments, research groups or journals (sources).
    Returns the ids that the other ImpactU tools take."""
    if kind == "person":
        path = f"/completer/person/{seg(text)}"
    elif kind == "source":
        path = f"/completer/sources/{seg(text)}"
    else:
        path = f"/completer/affiliations/{kind}/{seg(text)}"
    d = await call(path)
    out = []
    for x in d if isinstance(d, list) else d.get("data") or []:
        s = x.get("_source") or {}
        item = {"id": x.get("_id"), "name": x.get("full_name") or x.get("name") or s.get("full_name")}
        if s.get("products_count") is not None:
            item["products_count"] = s.get("products_count")
        if s.get("affiliations"):
            item["affiliations"] = [a.get("name") for a in s["affiliations"][:3] if isinstance(a, dict)]
        if s.get("relations"):
            item["part_of"] = s["relations"][:3]
        if s.get("publisher"):
            item["publisher"] = s["publisher"]
        out.append(item)
    return {"kind": kind, "matches": out}


@tool("Search researchers")
async def search_people(
    query: Annotated[str, Field(description="Name or keywords.")],
    page: Page = 1,
    page_size: PageSize = 10,
    sort: Annotated[str, Field(description="citations_desc (default), products_desc, alphabetical_asc, ...")] = "citations_desc",
) -> dict:
    """Search researchers by name or keywords, with their affiliations, h-index and Minciencias category."""
    d = await call("/search/person", {"keywords": query, "max": page_size, "page": page, "sort": sort, "view": "summary"})
    return {**C.page_meta(d.get("meta"), page, page_size), "people": [C.person(p) for p in d.get("data") or []]}


@tool("Get researcher")
async def get_person(person_id: Annotated[str, Field(description="Person id, e.g. '0000177733'.")]) -> dict:
    """Profile of a researcher: affiliations over time (institution, faculty, department, group), products,
    citations, h-index, latest Minciencias category and external ids (ORCID, Scholar, OpenAlex, Scienti)."""
    d = await call(f"/person/{seg(person_id)}", {"view": "full"})
    return C.person(d.get("data") or {})


@tool("Search affiliations")
async def search_affiliations(
    affiliation_type: Annotated[Literal["institution", "faculty", "department", "group"], Field(description="Kind of affiliation.")],
    query: Annotated[str | None, Field(description="Name or keywords.")] = None,
    groups_ranking: GroupsRanking = None,
    page: Page = 1,
    page_size: PageSize = 10,
    sort: Annotated[str, Field(description="citations_desc (default), products_desc, alphabetical_asc, ...")] = "citations_desc",
) -> dict:
    """Search institutions, faculties, departments or research groups, with products, citations, h-index and category."""
    d = await call(f"/search/affiliations/{affiliation_type}",
                   {"keywords": query, "groups_ranking": groups_ranking, "max": page_size, "page": page, "sort": sort, "view": "summary"})
    return {**C.page_meta(d.get("meta"), page, page_size), "affiliations": [C.affiliation(a) for a in d.get("data") or []]}


@tool("Get affiliation")
async def get_affiliation(
    affiliation_type: Annotated[Literal["institution", "faculty", "department", "group"], Field(description="Kind of affiliation.")],
    affiliation_id: Annotated[str, Field(description="ROR id for institutions (03bp5hc83), COL code for groups, or the faculty/department id.")],
    include_units: Annotated[bool, Field(description="Also list its faculties, departments and groups (and authors for groups).")] = False,
    max_units: Annotated[int, Field(ge=1, le=500, description="Maximum units listed per kind.")] = 50,
) -> dict:
    """Profile of an institution, faculty, department or research group; optionally its internal units."""
    d = await call(f"/affiliation/{affiliation_type}/{seg(affiliation_id)}", {"view": "full"})
    out = C.affiliation(d.get("data") or {})
    if include_units:
        rel = await call(f"/affiliation/{affiliation_type}/{seg(affiliation_id)}/affiliations")
        for k, v in (rel or {}).items():
            if isinstance(v, list) and v:
                out[f"{k}_count"] = len(v)
                out[k] = [{"id": x.get("id"), "name": x.get("name") or x.get("full_name")} for x in v[:max_units] if isinstance(x, dict)]
    return out


@tool("Search journals")
async def search_sources(
    query: Annotated[str | None, Field(description="Journal name, ISSN or words of the name (same syntax as search_products). Leave empty to list with filters only.")] = None,
    open_access: Annotated[str | None, Field(description=(
        "Open-access status, comma-separated: open (any), diamond (no APC), gold, hybrid, closed. ImpactU marks a journal "
        "diamond also when it merely has no APC recorded; for a vetted 'no APC' require in_doaj=true."))] = None,
    source_types: Annotated[str | None, Field(description="Comma-separated: journal, conference, book series, repository, ebook platform.")] = None,
    scimago_quartiles: Annotated[str | None, Field(description="Best Scimago quartile, comma-separated: Q1, Q2, Q3, Q4, '-' (none).")] = None,
    apc_range: Annotated[str | None, Field(description="APC range 'MIN,MAX' in USD, e.g. '0,1000'. Journals with no APC recorded never match: use open_access='diamond' instead.")] = None,
    topics: Annotated[str | None, Field(description="OpenAlex topics TN, comma-separated (domains, fields and subfields give 0 results for journals; use subject instead).")] = None,
    subject: Annotated[str | None, Field(description=(
        "Subject category words, matched at word starts in the journal's Scimago/DOAJ categories, e.g. 'ecolog' matches "
        "Ecology and Ecological Modeling but not Gynecology. Several alternatives with '|': 'ecolog|conservation'."))] = None,
    min_h_index: Annotated[int | None, Field(ge=0, description="Keep journals whose latest Scimago h-index is at least this.")] = None,
    max_h_index: Annotated[int | None, Field(ge=0, description="Keep journals whose latest Scimago h-index is at most this.")] = None,
    in_doaj: Annotated[bool | None, Field(description="true: only journals listed in DOAJ (vetted open access and APC data).")] = None,
    sort: Annotated[Literal["citations_desc", "products_desc", "alphabetical_asc", "h_index_desc"], Field(description=(
        "citations_desc and products_desc count Colombian products in ImpactU; h_index_desc is the Scimago h-index."))] = "citations_desc",
    page: Page = 1,
    page_size: PageSize = 10,
) -> dict:
    """Search journals and other publication sources by name and filters: open-access status (diamond = no APC),
    Scimago quartile, APC range, subject category, minimum Scimago h-index, DOAJ listing. Each source comes with
    publisher, ISSN, open access, APC, quartile, h-index and subjects.

    The h-index range goes to the API (h_index_range) where it supports it. subject, in_doaj, sort=h_index_desc and,
    on older API versions, the h-index range are applied by this server over the API's matches, scanning up to
    3,000 of them; if `complete` is false, narrow with open_access, scimago_quartiles or source_types (for example
    one quartile per call) and merge."""
    h_range = min_h_index is not None or max_h_index is not None
    if not any((query, open_access, source_types, scimago_quartiles, apc_range, topics, subject, h_range, in_doaj)):
        raise ToolError("Give a query or at least one filter.")
    if min_h_index is not None and max_h_index is not None and min_h_index > max_h_index:
        raise ToolError("min_h_index is larger than max_h_index.")
    params = {"keywords": query, "status": open_access, "source_types": source_types, "scimago_quartiles": scimago_quartiles,
              "apc_range": apc_range, "topics": topic_urls(topics),
              "sort": "citations_desc" if sort == "h_index_desc" else sort}
    h_in_api = h_range and await api_has_h_index_range()
    if h_in_api:
        params["h_index_range"] = f"{min_h_index or 0}" + (f",{max_h_index}" if max_h_index is not None else "")
    local = subject or (h_range and not h_in_api) or in_doaj is not None or sort == "h_index_desc"
    if not local:
        d = await call("/search/sources", {**params, "max": page_size, "page": page})
        return {**C.page_meta(d.get("meta"), page, page_size), "sources": [C.source(s) for s in d.get("data") or []]}
    pattern = re.compile(r"\b(?:" + "|".join(re.escape(w.strip()) for w in subject.split("|") if w.strip()) + ")", re.I) if subject else None
    rows, scanned, candidates, api_page = [], 0, None, 1
    while scanned < SOURCE_SCAN_LIMIT:
        d = await call("/search/sources", {**params, "max": 250, "page": api_page})
        data = [s for s in d.get("data") or [] if isinstance(s, dict)]
        candidates = (d.get("meta") or {}).get("count", candidates)
        scanned += len(data)
        for s in data:
            row = C.source(s)
            if pattern and not any(pattern.search(x) for x in C.subjects(s)):
                continue
            if min_h_index is not None and (row.get("scimago_h_index") or -1) < min_h_index:
                continue
            if max_h_index is not None and (row.get("scimago_h_index") is None or row["scimago_h_index"] > max_h_index):
                continue
            if in_doaj is not None and bool(row.get("in_doaj")) != in_doaj:
                continue
            rows.append(row)
        if not data or not ((d.get("meta") or {}).get("cursor") or {}).get("next"):
            break
        api_page += 1
    if sort == "h_index_desc":
        rows.sort(key=lambda r: -(r.get("scimago_h_index") or -1))
    complete = candidates is None or scanned >= candidates
    out = {"total": len(rows), "page": page, "page_size": page_size, "has_more": page * page_size < len(rows),
           "complete": complete, "api_matches": candidates, "scanned": scanned,
           "sources": rows[(page - 1) * page_size: page * page_size]}
    if not complete:
        out["note"] = (f"Only the first {scanned} of {candidates} API matches were scanned: `total` is a lower bound. "
                       "Narrow with open_access, scimago_quartiles or source_types and merge the calls.")
    return out


@tool("Get journal")
async def get_source(source_id: Annotated[str, Field(description="ImpactU source (journal) id, as returned by search_sources or autocomplete.")]) -> dict:
    """Profile of a journal or publication source."""
    d = await call(f"/source/{seg(source_id)}", {"view": "full"})
    return C.source(d.get("data") or {})


def trim(value, max_items):
    """Cap every list in a nested structure at max_items, noting how many were left out."""
    if isinstance(value, list):
        items = [trim(v, max_items) for v in value[:max_items]]
        if len(value) > max_items:
            items.append({"_truncated": f"{len(value) - max_items} more items not shown"})
        return items
    if isinstance(value, dict):
        return {k: trim(v, max_items) for k, v in value.items()}
    return value


@tool("Get indicator")
async def get_indicator(
    entity_type: Annotated[EntityType, Field(description="person, institution, faculty, department, group or source.")],
    entity_id: Annotated[str, Field(description="Id of the person, affiliation or journal.")],
    indicator: Annotated[str, Field(description=(
        "Indicator name. Affiliations: " + ", ".join(INDICATORS["affiliation"]) + ". Persons: "
        + ", ".join(INDICATORS["person"]) + ". Sources: annual_scimago_quartile. Some apply only to some "
        "affiliation levels (e.g. citations_by_faculty only to institutions)."))],
    years: Years = None,
    product_types: ProductTypes = None,
    open_access: OpenAccess = None,
    countries: Countries = None,
    authors_count: AuthorsCount = None,
    topics: Topics = None,
    max_items: Annotated[int, Field(ge=5, le=300, description="Maximum entries kept in each list of the result.")] = 60,
) -> dict:
    """Ready-made indicators computed by ImpactU over all matching products (no paging): citations per year,
    open-access articles per year, Scimago quartiles, products by type or subject, co-authorship by country,
    h-index or citations by faculty/department/group, APC expenses, authors by sex and age, and more."""
    family = "person" if entity_type == "person" else "source" if entity_type == "source" else "affiliation"
    if indicator not in INDICATORS[family]:
        raise ToolError(f"Unknown indicator for {entity_type}. Valid: {', '.join(INDICATORS[family])}")
    params = {"plot": indicator, **product_filters(years, product_types, open_access, countries, authors_count, topics=topics)}
    d = await call(products_path(entity_type, entity_id), params)
    if isinstance(d, dict) and isinstance(d.get("plot"), dict) and d["plot"].get("type") == "FeatureCollection":
        d = {**d, "plot": C.map_rows(d["plot"])}
    return {"entity_type": entity_type, "entity_id": entity_id, "indicator": indicator, "result": trim(d, max_items)}


@tool("Get filter options")
async def get_filter_options(
    scope: Annotated[Literal["search", "person", "institution", "faculty", "department", "group", "source"],
                     Field(description="'search' for search_products, otherwise the entity whose products you list.")] = "search",
    entity_id: Annotated[str | None, Field(description="Entity id when scope is not 'search'.")] = None,
    query: Annotated[str | None, Field(description="Search words, when scope is 'search'.")] = None,
    topics: Annotated[str | None, Field(description=(
        "Restrict to these OpenAlex domains/fields/subfields/topics (as in search_products); the topic tree then shows "
        "only their branches, e.g. topics='fields/31' with topic_level='topic' lists the physics topics."))] = None,
    topic_level: Annotated[TopicLevel, Field(description="How deep to list the topic tree: domain, field, subfield or topic.")] = "field",
    max_options: Annotated[int, Field(ge=5, le=200, description="Maximum options listed per filter.")] = 40,
) -> dict:
    """Valid values (with counts) for the product filters: product types, open-access status, countries,
    author and group rankings, institution types, year and author-count ranges, and the OpenAlex subject tree
    (domain > field > subfield > topic, flattened down to topic_level) whose values go in `topics`."""
    if scope == "search":
        path, params = "/search/works/filters", {"keywords": query, "topics": topic_urls(topics)}
    else:
        if not entity_id:
            raise ToolError("entity_id is required for this scope.")
        path, params = products_path(scope, entity_id) + "/filters", {"topics": topic_urls(topics)}
    d = await call(path, params)
    out = {}
    for k, v in (d or {}).items():
        if k == "topics" and isinstance(v, list):
            out[k] = topic_rows(v, topic_level, max_options)
        elif isinstance(v, list):
            opts = [{kk: o.get(kk) for kk in ("value", "label", "count") if o.get(kk) is not None} for o in v if isinstance(o, dict)]
            out[k] = opts[:max_options] + ([{"_truncated": f"{len(opts) - max_options} more"}] if len(opts) > max_options else [])
        else:
            out[k] = v
    return out


@tool("Get database info")
async def get_database_info() -> dict:
    """Totals in ImpactU (products, people, institutions, groups, journals, patents, projects, open access)
    and the date of the last data update."""
    d = await call("/info")
    out = dict(d)
    if "db_update" in out:
        out["db_update_date"] = C.date(out["db_update"])
    out["api_base"] = API_BASE
    return out


@mcp.custom_route("/healthz", methods=["GET"], include_in_schema=False)
async def healthz(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "version": __version__, "api_base": API_BASE})


@mcp.custom_route("/static/montserrat.woff2", methods=["GET"], include_in_schema=False)
async def font(request: Request) -> Response:
    """The landing page's font (Montserrat, SIL Open Font License 1.1: static/OFL.txt), so no font service sees visitors."""
    return Response(landing.FONT, media_type="font/woff2", headers={"cache-control": "public, max-age=31536000, immutable"})


@mcp.custom_route("/", methods=["GET"], include_in_schema=False)
async def home(request: Request) -> Response:
    """Browsers get the landing page; scripts get the same facts as JSON. Both show this server's own URL."""
    url = f"{request.url.scheme}://{request.url.netloc}/mcp"
    vary = {"vary": "accept"}
    if "text/html" in request.headers.get("accept", ""):
        return HTMLResponse(landing.render(url, API_BASE, __version__), headers=vary)
    return JSONResponse({
        "name": "ImpactU MCP server", "version": __version__, "mcp_endpoint": url, "api_base": API_BASE,
        "how_to_use": f"Claude: Settings > Connectors > Add custom connector, URL {url}. "
                      f"ChatGPT: Plugins > Add custom MCP server, URL {url}, no authentication. "
                      f"Claude Code: claude mcp add --transport http impactu {url}",
        "data": "https://impactu.colav.co", "docs": "https://help.impactu.colav.co",
    }, headers=vary)


def build_app():
    hosts = [h.strip() for h in os.environ.get("MCP_PUBLIC_HOSTS", "").split(",") if h.strip()]
    # hosting platforms that announce the public host name themselves (Render, Hugging Face Spaces)
    hosts += [os.environ[v] for v in ("RENDER_EXTERNAL_HOSTNAME", "SPACE_HOST") if os.environ.get(v)]
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*", *hosts, *[f"{h}:*" for h in hosts]],
        allowed_origins=["http://127.0.0.1:*", "http://localhost:*", "https://claude.ai", "https://claude.com",
                         "https://chatgpt.com", *[f"https://{h}" for h in hosts]],
    )
    inner = mcp.streamable_http_app(stateless_http=True, json_response=True, transport_security=security,
                                    host=os.environ.get("HOST", "127.0.0.1"))
    return probe_friendly(inner)


def probe_friendly(inner):
    """Answer HEAD, OPTIONS and DELETE on /mcp with 200/204 instead of 405.

    Claude's connector check (on Free accounts) probes the URL before connecting and reads a 405 as "this server
    wants sign-in". The server is stateless, so there is no session for a DELETE to end. The bare host also works as
    the endpoint (a connector URL entered without /mcp): everything but GET and HEAD on / goes to /mcp.
    A person who opens /mcp in a browser is sent to the landing page at / instead of getting a 406; MCP clients
    ask for text/event-stream or JSON, never for text/html first, so they are not affected.
    """
    allow = [(b"allow", b"GET, POST, DELETE, HEAD, OPTIONS")]

    async def app(scope, receive, send):
        if scope["type"] == "http" and scope["path"] == "/" and scope["method"] not in ("GET", "HEAD"):
            scope = {**scope, "path": "/mcp", "raw_path": b"/mcp"}
        if (scope["type"] == "http" and scope["method"] == "GET" and scope["path"].rstrip("/") == "/mcp"
                and dict(scope["headers"]).get(b"accept", b"").startswith(b"text/html")):
            await send({"type": "http.response.start", "status": 302, "headers": [(b"location", b"/")]})
            await send({"type": "http.response.body", "body": b""})
            return
        if scope["type"] == "http" and scope["path"].rstrip("/") == "/mcp" and scope["method"] in ("HEAD", "OPTIONS", "DELETE"):
            if scope["method"] == "HEAD":
                status, headers = 200, [(b"content-type", b"application/json")]
            elif scope["method"] == "DELETE":
                status, headers = 204, []
            else:
                origin = dict(scope["headers"]).get(b"origin", b"*")
                status, headers = 204, [(b"access-control-allow-origin", origin),
                                        (b"access-control-allow-methods", b"GET, POST, DELETE, OPTIONS"),
                                        (b"access-control-allow-headers", b"*"),
                                        (b"access-control-expose-headers", b"mcp-session-id, mcp-protocol-version"),
                                        (b"access-control-max-age", b"86400"), (b"vary", b"origin")]
            await send({"type": "http.response.start", "status": status, "headers": allow + headers})
            await send({"type": "http.response.body", "body": b""})
            return
        await inner(scope, receive, send)

    return app


app = build_app()


def main():
    import uvicorn

    uvicorn.run("impactu_mcp.server:app", host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")),
                workers=int(os.environ.get("WORKERS", "1")), proxy_headers=True, forwarded_allow_ips="*",
                log_level=os.environ.get("LOG_LEVEL", "info"))


if __name__ == "__main__":
    main()
