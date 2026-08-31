from __future__ import annotations

import asyncio
import json
import re
from html import unescape
from collections.abc import Iterable
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import quote_plus, unquote, urlparse

import httpx

from app.connectors.base import ScoreResult

BOURSORAMA_BASE_URL = "https://www.boursorama.com/bourse/opcvm/cours"
QUANTALYS_HOME_URL = "https://www.quantalys.com/"
QUANTALYS_INDEX_URL = "https://html.duckduckgo.com/html/"
EventCallback = Callable[[str, str], Awaitable[None]]


def _clean(value: str) -> str:
    return " ".join(value.replace("\xa0", " ").split())


def _error_summary(error: Exception) -> str:
    lines = str(error).splitlines()
    message = lines[0].strip() if lines else ""
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


def _code_from_url(url: str) -> str:
    path = urlparse(url).path.rstrip("/")
    return path.rsplit("/", 1)[-1] if path else ""


def _metric_rows(scores: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for section, values in scores.items():
        if not isinstance(values, dict):
            rows.append({"section": section, "label": "", "fonds": str(values), "categorie": ""})
            continue
        for label, value in values.items():
            if isinstance(value, dict):
                rows.append(
                    {
                        "section": section,
                        "label": label,
                        "fonds": str(value.get("fonds", "")),
                        "categorie": str(value.get("categorie", "")),
                    }
                )
            else:
                rows.append(
                    {"section": section, "label": label, "fonds": str(value), "categorie": ""}
                )
    return rows


def _quantalys_urls_from_search_html(content: str) -> list[str]:
    decoded = unquote(unescape(content))
    candidates = re.findall(
        r"https?://(?:www\.)?quantalys\.com/Fonds/(?:Synthese/)?(\d+)",
        decoded,
        re.IGNORECASE,
    )
    return [f"https://www.quantalys.com/Fonds/{code}" for code in dict.fromkeys(candidates)]


def _quantalys_url_from_products(products: Any, isin: str) -> str:
    if not isinstance(products, list):
        return ""
    for product in products:
        if not isinstance(product, dict):
            continue
        if str(product.get("sCodeISIN", "")).casefold() != isin.casefold():
            continue
        product_id = str(product.get("ID_Produit", "")).strip()
        if product_id.isdigit():
            return f"https://www.quantalys.com/Fonds/{product_id}"
    return ""


class FundWebConnector:
    """Collect Boursorama and Quantalys data with one Playwright browser per batch."""

    source = "fund_web"

    def __init__(
        self,
        *,
        headless: bool = True,
        timeout_seconds: float = 30.0,
        workers: int = 10,
        quantalys_url_template: str = "",
    ) -> None:
        self.headless = headless
        self.timeout_ms = int(timeout_seconds * 1000)
        self.workers = max(1, workers)
        self.quantalys_url_template = quantalys_url_template

    async def fetch_scores(self, isin: str) -> ScoreResult:
        return (await self.fetch_scores_batch([isin]))[isin]

    async def fetch_scores_batch(
        self,
        isins: Iterable[str],
        on_result: Callable[[str, ScoreResult], Awaitable[None]] | None = None,
        on_event: EventCallback | None = None,
        include_quantalys: bool = True,
    ) -> dict[str, ScoreResult]:
        isin_list = list(dict.fromkeys(isins))
        if not isin_list:
            return {}

        try:
            from playwright.async_api import async_playwright
        except ImportError:
            results = {
                isin: ScoreResult(
                    source=self.source,
                    error="Playwright is not installed; run `just install` then `just scraper-install`",
                )
                for isin in isin_list
            }
            if on_result is not None:
                for isin, result in results.items():
                    await on_result(isin, result)
            return results

        results: dict[str, ScoreResult] = {}
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(
                headless=self.headless,
                args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
            )
            context = await browser.new_context(
                locale="fr-FR",
                timezone_id="Europe/Paris",
                user_agent=(
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "Chrome/123.0.0.0 Safari/537.36"
                ),
            )
            await context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
            )
            queue: asyncio.Queue[str] = asyncio.Queue()
            for isin in isin_list:
                queue.put_nowait(isin)

            async def scrape_worker() -> None:
                page = await context.new_page()
                page.set_default_timeout(self.timeout_ms)
                page.set_default_navigation_timeout(self.timeout_ms * 4)
                try:
                    while True:
                        try:
                            isin = queue.get_nowait()
                        except asyncio.QueueEmpty:
                            return
                        try:
                            await self._emit(on_event, isin, "démarrage du scraping")
                            result = await self._scrape_one(
                                page,
                                isin,
                                on_event,
                                include_quantalys=include_quantalys,
                            )
                        except Exception as exc:
                            result = ScoreResult(
                                source=self.source,
                                source_url=f"{BOURSORAMA_BASE_URL}/{isin}",
                                error=f"{type(exc).__name__}: {exc}",
                            )
                        results[isin] = result
                        if on_result is not None:
                            await on_result(isin, result)
                        queue.task_done()
                finally:
                    await page.close()

            try:
                worker_count = min(self.workers, len(isin_list))
                await asyncio.gather(*(scrape_worker() for _ in range(worker_count)))
            finally:
                await context.close()
                await browser.close()
        return results

    @staticmethod
    async def _emit(callback: EventCallback | None, isin: str, message: str) -> None:
        if callback is not None:
            await callback(isin, message)

    async def _scrape_one(
        self,
        page: Any,
        isin: str,
        on_event: EventCallback | None = None,
        *,
        include_quantalys: bool = True,
    ) -> ScoreResult:
        boursorama_url = f"{BOURSORAMA_BASE_URL}/{quote_plus(isin)}"
        await self._emit(on_event, isin, "ouverture de Boursorama")
        await page.goto(boursorama_url, wait_until="domcontentloaded")
        await self._accept_cookies(page)
        boursorama_fields = await self._extract_boursorama(page)
        has_boursorama_page = bool(
            boursorama_fields.get("risk_level")
            or boursorama_fields.get("morningstar_rating") != "NC"
        )
        await self._emit(
            on_event,
            isin,
            (
                "Boursorama chargé"
                f" — code {boursorama_fields.get('boursorama_code', 'introuvable')}"
                f", note Morningstar {boursorama_fields['morningstar_rating']}"
                f", risque {boursorama_fields.get('risk_score', 'NC')}"
            ),
        )

        source_urls = [page.url]
        errors: list[str] = []
        if not has_boursorama_page:
            errors.append(f"Boursorama: fiche introuvable pour {isin}")
        if not include_quantalys:
            await self._emit(on_event, isin, "mode Boursorama seul — Quantalys ignoré")
            return ScoreResult(
                source=self.source,
                fields=boursorama_fields,
                source_url=source_urls[0],
                error="; ".join(errors),
            )

        quantalys_url = await self._resolve_quantalys_url(page, isin, on_event)
        if quantalys_url:
            try:
                await self._emit(on_event, isin, f"ouverture de Quantalys {quantalys_url}")
                await page.goto(quantalys_url, wait_until="domcontentloaded")
                await self._accept_cookies(page)
                await self._assert_quantalys_isin(page, isin)
                await self._emit(on_event, isin, "fiche Quantalys validée")
                await self._select_five_year_period(page)
                await self._emit(on_event, isin, "période Quantalys « 5 ans » sélectionnée")
                boursorama_fields.update(await self._extract_quantalys(page))
                boursorama_fields["quantalys_code"] = _code_from_url(page.url)
                metrics = json.loads(boursorama_fields["quantalys_metrics"])
                history = json.loads(boursorama_fields["quantalys_history"])
                await self._emit(
                    on_event,
                    isin,
                    f"Quantalys extrait — {len(metrics)} indicateur(s), {len(history)} point(s)",
                )
                source_urls.append(page.url)
            except Exception as exc:
                errors.append(f"Quantalys: {_error_summary(exc)}")
        else:
            errors.append(f"Quantalys: aucun fonds trouvé pour {isin}")

        return ScoreResult(
            source=self.source,
            fields=boursorama_fields,
            source_url="; ".join(dict.fromkeys(source_urls)),
            error="; ".join(errors),
        )

    async def _resolve_quantalys_url(
        self,
        page: Any,
        isin: str,
        on_event: EventCallback | None = None,
    ) -> str:
        if self.quantalys_url_template:
            await self._emit(on_event, isin, "résolution Quantalys via le modèle configuré")
            return self.quantalys_url_template.format(isin=quote_plus(isin))

        await self._emit(on_event, isin, "recherche de l’ISIN sur Quantalys")
        await page.goto(QUANTALYS_HOME_URL, wait_until="domcontentloaded")
        await self._accept_cookies(page)
        products = await page.evaluate(
            """async isin => {
                const params = new URLSearchParams({sSearch: isin, maxItem: '6'});
                const response = await fetch(`/Recherche/Produits?${params}`);
                if (!response.ok) throw new Error(`Recherche Quantalys HTTP ${response.status}`);
                return response.json();
            }""",
            isin,
        )
        product_url = _quantalys_url_from_products(products, isin)
        if product_url:
            await self._emit(on_event, isin, "fiche trouvée par la recherche Quantalys")
            return product_url

        await self._emit(on_event, isin, "recherche Quantalys vide — consultation de l’index de secours")
        try:
            candidates = await self._indexed_quantalys_urls(isin)
            await self._emit(
                on_event,
                isin,
                f"index de secours — {len(candidates)} fiche(s) candidate(s)",
            )
        except Exception as exc:
            await self._emit(on_event, isin, f"index de secours indisponible — {_error_summary(exc)}")
            candidates = []
        for candidate in candidates:
            try:
                await page.goto(candidate, wait_until="domcontentloaded")
                await self._accept_cookies(page)
                await self._assert_quantalys_isin(page, isin)
                await self._emit(on_event, isin, f"fiche de secours validée — {candidate}")
                return page.url
            except Exception as exc:
                await self._emit(
                    on_event,
                    isin,
                    f"fiche candidate rejetée — {candidate} — {_error_summary(exc)}",
                )
                continue
        await self._emit(on_event, isin, "aucune fiche Quantalys valide trouvée")
        return ""

    async def _indexed_quantalys_urls(self, isin: str) -> list[str]:
        query = f'site:quantalys.com/Fonds/ "{isin}"'
        async with httpx.AsyncClient(
            timeout=self.timeout_ms / 1000,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            response = await client.get(QUANTALYS_INDEX_URL, params={"q": query})
            response.raise_for_status()
        return _quantalys_urls_from_search_html(response.text)

    async def _assert_quantalys_isin(self, page: Any, isin: str) -> None:
        body_text = await page.locator("body").inner_text()
        if isin.casefold() not in body_text.casefold():
            raise RuntimeError(f"la fiche Quantalys ne correspond pas à {isin}")

    @staticmethod
    def _absolute_quantalys_url(href: str) -> str:
        if href.startswith("http"):
            return href
        return f"https://www.quantalys.com/{href.lstrip('/')}"

    async def _accept_cookies(self, page: Any) -> None:
        consent_selectors = (
            "#tarteaucitronPersonalize2",
            "#tarteaucitronPersonalize",
            "#tarteaucitronAllAllowed",
            "button:has-text('Tout accepter')",
        )
        for _ in range(4):
            for frame in page.frames:
                for selector in consent_selectors:
                    control = frame.locator(selector).first
                    if not await control.count():
                        continue
                    try:
                        if await control.is_visible():
                            await control.click(force=True, timeout=2_000)
                            await page.wait_for_timeout(250)
                            return
                    except Exception:
                        continue

                buttons = frame.locator("button, a, [role='button']")
                for index in range(await buttons.count()):
                    button = buttons.nth(index)
                    try:
                        text = _clean(await button.inner_text())
                        if not re.search(r"accepter|continuer|continue", text, re.IGNORECASE):
                            continue
                        if await button.is_visible():
                            await button.click(force=True, timeout=2_000)
                            await page.wait_for_timeout(250)
                            return
                    except Exception:
                        continue
            await page.wait_for_timeout(250)

        # Le gestionnaire peut rester affiché sans bouton actionnable. Il ne
        # doit pas empêcher l'accès à un contrôle public de la page.
        await page.evaluate(
            """() => {
                const root = document.querySelector('#tarteaucitronRoot');
                if (root) {
                    root.style.pointerEvents = 'none';
                    root.setAttribute('aria-hidden', 'true');
                }
            }"""
        )

    async def _extract_boursorama(self, page: Any) -> dict[str, str]:
        fields = {
            "boursorama_code": _code_from_url(page.url),
            "morningstar_rating": "NC",
        }
        rating = page.locator("fieldset.c-rating").first
        if await rating.count():
            aria_label = await rating.get_attribute("aria-label") or ""
            match = re.search(r"(\d+)\s+étoiles?\s+sur\s+5", aria_label, re.IGNORECASE)
            if match:
                parsed_rating = int(match.group(1))
                fields["morningstar_rating"] = (
                    str(parsed_rating) if 1 <= parsed_rating <= 5 else "NC"
                )

        gauge = page.locator("div.c-gauge[data-gauge]").first
        if await gauge.count():
            current = await gauge.get_attribute("data-gauge-current-step") or ""
            steps = await gauge.get_attribute("data-gauge-steps") or ""
            fields["risk_level"] = current
            fields["risk_score"] = f"{current}/{steps}" if current and steps else current
        return fields

    async def _select_five_year_period(self, page: Any) -> None:
        await self._accept_cookies(page)
        period = re.compile(r"^\s*5\s*ans?\s*$", re.IGNORECASE)
        for frame in page.frames:
            controls = frame.locator(
                "button, a, label, [role='button'], input[type='button'], input[type='radio']"
            )
            for index in range(await controls.count()):
                control = controls.nth(index)
                try:
                    text = _clean(await control.inner_text())
                    if not text:
                        text = _clean(await control.get_attribute("value") or "")
                    if not period.fullmatch(text) or not await control.is_visible():
                        continue
                    await control.scroll_into_view_if_needed()
                    try:
                        await control.click(timeout=5_000)
                    except Exception:
                        await control.click(force=True, timeout=5_000)
                    await page.wait_for_timeout(1_000)
                    return
                except Exception:
                    continue
        raise RuntimeError("le contrôle « 5 ans » est introuvable")

    async def _extract_quantalys(self, page: Any) -> dict[str, str]:
        scores: dict[str, Any] = {}
        current_section = "Performances"
        rows = page.locator("div.panel-body table tbody tr")
        for index in range(await rows.count()):
            row = rows.nth(index)
            cells = [_clean(value) for value in await row.locator("td").all_inner_texts()]
            if not cells:
                heading = _clean(await row.inner_text())
                current_section = heading or current_section
                continue
            if len(cells) == 1:
                current_section = cells[0]
                continue
            scores.setdefault(current_section, {})[cells[0]] = (
                {"fonds": cells[1], "categorie": cells[2]} if len(cells) >= 3 else cells[1]
            )

        history = await page.evaluate(
            """() => {
                const candidates = [...document.querySelectorAll('[data-chart-serie]')]
                  .map(node => { try { return JSON.parse(node.dataset.chartSerie) } catch (_) { return null } })
                  .filter(item => item?.dataProvider?.length);
                const chart = candidates.sort((a, b) => b.dataProvider.length - a.dataProvider.length)[0];
                let provider = chart?.dataProvider
                  || (window.AmCharts?.charts || [])
                    .filter(item => item?.dataProvider?.length)
                    .sort((a, b) => b.dataProvider.length - a.dataProvider.length)[0]?.dataProvider
                  || [];
                if (!provider.length) {
                  const highchart = (window.Highcharts?.charts || [])
                    .filter(item => item?.series?.some(series => series?.points?.length))
                    .sort((a, b) => {
                      const left = Math.max(...a.series.map(series => series.points?.length || 0));
                      const right = Math.max(...b.series.map(series => series.points?.length || 0));
                      return right - left;
                    })[0];
                  if (highchart) {
                    const series = highchart.series.filter(item => item?.points?.length);
                    const dates = [...new Set(series.flatMap(item => item.points.map(point => point.x)))].sort();
                    provider = dates.map(date => {
                      const point = {x: date};
                      series.forEach((item, index) => {
                        point[`y_${index}`] = item.points.find(value => value.x === date)?.y ?? null;
                      });
                      return point;
                    });
                  }
                }
                return provider.map(point => ({
                  date: point.x ?? null,
                  fonds: point.y_0 ?? null,
                  categorie: point.y_1 ?? null,
                  reference: point.y_2 ?? null
                }));
            }"""
        )
        return {
            "quantalys_metrics": json.dumps(_metric_rows(scores), ensure_ascii=False),
            "quantalys_history": json.dumps(history, ensure_ascii=False),
        }
