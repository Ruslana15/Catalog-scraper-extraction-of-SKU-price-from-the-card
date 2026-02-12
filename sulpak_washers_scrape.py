import re
import time
from urllib.parse import urljoin

import pandas as pd
from playwright.sync_api import sync_playwright

BASE = "https://www.sulpak.kg"
CATALOG_URL = "https://www.sulpak.kg/f/stiralniye_mashiniy"


def parse_total_pages_from_rendered_html(html: str) -> int:
    # Пытаемся достать максимальный номер страницы из ссылок ?page=
    pages = [int(x) for x in re.findall(r"[?&]page=(\d+)", html)]
    return max(pages) if pages else 1


def extract_product_urls_from_rendered_html(html: str) -> list[str]:
    # В рендернутом HTML будут нормальные ссылки /g/...
    urls = set(re.findall(r'href="(/g/[^"]+)"', html))
    return sorted(urljoin(BASE, u) for u in urls)


def parse_product_from_rendered_html(html: str, url: str) -> dict:
    # Название (h1)
    name = None
    m_name = re.search(r"<h1[^>]*>(.*?)</h1>", html, flags=re.S | re.I)
    if m_name:
        name = re.sub(r"<.*?>", "", m_name.group(1)).strip()

    # SKU (Код товара)
    sku = None
    m_sku = re.search(r"Код товара:\s*(\d+)", re.sub(r"\s+", " ", html))
    if m_sku:
        sku = m_sku.group(1)

    # Цена: берём первую встреченную "xxxx сом" в верхней части страницы
    price_som = None
    text = re.sub(r"\s+", " ", html)
    m_price = re.search(r"(\d[\d\s]{2,})\s*сом", text)
    if m_price:
        price_som = int(m_price.group(1).replace(" ", ""))

    return {"name": name, "sku": sku, "price_som": price_som, "url": url}


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)  # если хочешь видеть браузер: False
        page = browser.new_page(locale="ru-RU")

        # 1) Открываем первую страницу каталога и ждём загрузки карточек
        page.goto(CATALOG_URL, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(1500)

        html_first = page.content()
        total_pages = parse_total_pages_from_rendered_html(html_first)
        print(f"Total pages (rendered): {total_pages}")

        # Если не нашли пагинацию, на всякий случай пробуем 6 (как ты говорила)
        if total_pages == 1:
            total_pages = 6
            print("Pagination not detected in HTML, fallback total_pages=6")

        # 2) Собираем ссылки на товары со всех страниц
        product_urls = set()
        for pg in range(1, total_pages + 1):
            url = CATALOG_URL if pg == 1 else f"{CATALOG_URL}?page={pg}"
            page.goto(url, wait_until="networkidle", timeout=60000)
            page.wait_for_timeout(1200)

            html = page.content()
            urls = extract_product_urls_from_rendered_html(html)
            product_urls.update(urls)
            print(f"Page {pg}/{total_pages}: +{len(urls)} links (total unique: {len(product_urls)})")

        product_urls = sorted(product_urls)

        # 3) Парсим каждую карточку
        rows = []
        for i, url in enumerate(product_urls, 1):
            try:
                page.goto(url, wait_until="networkidle", timeout=60000)
                page.wait_for_timeout(800)
                html = page.content()
                item = parse_product_from_rendered_html(html, url)
                rows.append(item)
                print(f"[{i}/{len(product_urls)}] OK: {item.get('sku')} | {item.get('name')}")
            except Exception as e:
                print(f"[{i}/{len(product_urls)}] FAIL: {url} -> {e}")

            time.sleep(0.2)

        browser.close()

    df = pd.DataFrame(rows)
    df = df[df["name"].notna()].drop_duplicates(subset=["sku", "url"], keep="first")

    out_csv = "sulpak_washing_machines.csv"
    df.to_csv(out_csv, index=False, encoding="utf-8-sig")
    print(f"Saved: {out_csv} | rows={len(df)}")


if __name__ == "__main__":
    main()
