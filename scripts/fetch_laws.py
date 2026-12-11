import json
import os
import re
import time
import requests
import urllib3
from bs4 import BeautifulSoup

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# (bdlaws_act_id, title, year, category, lang)
ACTS = [
    (957, "গণপ্রজাতন্ত্রী বাংলাদেশের সংবিধান (বাংলা)", "১৯৭২", "সাংবিধানিক", "বাংলা"),
    (367, "The Constitution of Bangladesh (English)", "1972", "সাংবিধানিক", "English"),
    (11, "The Penal Code (দণ্ডবিধি)", "1860", "ফৌজদারি", "English"),
    (75, "The Code of Criminal Procedure (CrPC)", "1898", "ফৌজদারি", "English"),
    (86, "The Code of Civil Procedure (CPC)", "1908", "দেওয়ানি", "English"),
    (24, "The Evidence Act (সাক্ষ্য আইন)", "1872", "সাক্ষ্য ও প্রমাণ", "English"),
    (36, "The Specific Relief Act (সুনির্দিষ্ট প্রতিকার)", "1877", "দেওয়ানি", "English"),
    (26, "The Contract Act (চুক্তি আইন)", "1872", "দেওয়ানি", "English"),
    (48, "The Transfer of Property Act (সম্পত্তি হস্তান্তর)", "1882", "দেওয়ানি", "English"),
    (88, "The Limitation Act (তামাদি আইন)", "1908", "দেওয়ানি", "English"),
    (46, "The Negotiable Instruments Act (চেক ডিজঅনার)", "1881", "বাণিজ্যিক", "English"),
    (952, "বাংলাদেশ শ্রম আইন, ২০০৬", "২০০৬", "বিশেষ আইন", "বাংলা"),
    (1444, "পারিবারিক আদালত আইন, ২০২৩", "২০২৩", "পারিবারিক", "বাংলা"),
    (1454, "ভূমি অপরাধ প্রতিরোধ ও প্রতিকার আইন, ২০২৩", "২০২৩", "ভূমি আইন", "বাংলা"),
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}


def fetch_html(act_id):
    urls = [
        f"http://bdlaws.minlaw.gov.bd/act-print-{act_id}.html",
        f"https://bdlaws.minlaw.gov.bd/act-print-{act_id}.html",
    ]
    for url in urls:
        for attempt in range(3):
            try:
                resp = requests.get(url, headers=HEADERS, timeout=45, verify=False)
                if resp.status_code == 200 and len(resp.text) > 500:
                    resp.encoding = "utf-8"
                    return resp.text
            except Exception as exc:
                print(f"  Attempt {attempt + 1} failed for {url}: {exc}")
                time.sleep(2)
    return None


def clean_block_text(el):
    paragraphs = el.find_all("p")
    if paragraphs:
        parts = []
        for p in paragraphs:
            txt = " ".join(p.get_text(" ", strip=True).split())
            if txt:
                parts.append(txt)
        if parts:
            return "\n\n".join(parts)
    return " ".join(el.get_text(" ", strip=True).split())


def extract_sec_num(text, fallback_idx):
    m = re.match(r"^[\[\(\s]*([০-৯0-9]+[A-Za-zক-হ]*)\s*[।৷.\-)]", text)
    if m:
        return m.group(1)
    return str(fallback_idx)


def parse_act(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()

    sections = []
    current_part = ""
    current_chapter = ""
    pending_head = ""

    selectors = ".act-part-no, .act-part-name, .act-chapter-no, .act-chapter-name, .txt-head, .txt-details"
    elements = soup.select(selectors)

    for el in elements:
        classes = el.get("class") or []
        text = clean_block_text(el)
        if not text:
            continue

        if "act-part-no" in classes:
            current_part = text
            current_chapter = ""
        elif "act-part-name" in classes:
            current_part = f"{current_part} — {text}" if current_part else text
        elif "act-chapter-no" in classes:
            current_chapter = text
        elif "act-chapter-name" in classes:
            current_chapter = f"{current_chapter}: {text}" if current_chapter else text
        elif "txt-head" in classes:
            pending_head = text
        elif "txt-details" in classes:
            sec_num = extract_sec_num(text, len(sections) + 1)
            chapter_label = " | ".join([x for x in [current_part, current_chapter] if x])
            sections.append({
                "sec": sec_num,
                "title": pending_head or f"ধারা/অনুচ্ছেদ {sec_num}",
                "chapter": chapter_label,
                "text": text,
            })
            pending_head = ""

    # Fallback if structured classes weren't found
    if not sections:
        body = soup.body or soup
        raw_lines = [line.strip() for line in body.get_text("\n").splitlines() if len(line.strip()) > 30]
        chunk_size = 8
        for i in range(0, len(raw_lines), chunk_size):
            chunk = "\n\n".join(raw_lines[i : i + chunk_size])
            sections.append({
                "sec": str((i // chunk_size) + 1),
                "title": f"অংশ {(i // chunk_size) + 1}",
                "chapter": "",
                "text": chunk,
            })

    return sections


def main():
    os.makedirs("www/data", exist_ok=True)
    index_list = []

    for act_id, title, year, category, lang in ACTS:
        print(f"Fetching {title} (act-{act_id})...")
        html = fetch_html(act_id)
        if not html:
            print(f"  WARNING: Could not fetch act-{act_id}, skipping.")
            continue

        sections = parse_act(html)
        print(f"  -> Extracted {len(sections)} sections/articles.")
        if not sections:
            continue

        file_name = f"{act_id}.json"
        book_payload = {
            "id": str(act_id),
            "title": title,
            "year": year,
            "category": category,
            "lang": lang,
            "sections": sections,
        }

        with open(os.path.join("www/data", file_name), "w", encoding="utf-8") as f:
            json.dump(book_payload, f, ensure_ascii=False)

        index_list.append({
            "id": str(act_id),
            "title": title,
            "year": year,
            "category": category,
            "lang": lang,
            "count": len(sections),
            "file": f"data/{file_name}",
        })
        time.sleep(0.5)

    if not index_list:
        raise RuntimeError("No acts could be fetched from bdlaws.minlaw.gov.bd!")

    with open("www/data/index.json", "w", encoding="utf-8") as f:
        json.dump(index_list, f, ensure_ascii=False)

    print(f"Successfully built offline database for {len(index_list)} complete law books.")


if __name__ == "__main__":
    main()
