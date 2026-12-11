import json
import os
import re
import time
from io import BytesIO
from urllib.parse import urljoin

import requests
import urllib3
from bs4 import BeautifulSoup
from pypdf import PdfReader

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# (bdlaws_act_id, title, year, category, lang)
ACTS = [
    (11, "দণ্ডবিধি ও পেনাল কোড (The Penal Code)", "1860", "ফৌজদারি", "English"),
    (75, "ফৌজদারি কার্যবিধি (CrPC — সিডিউল সহ)", "1898", "ফৌজদারি", "English"),
    (24, "সাক্ষ্য আইন (The Evidence Act)", "1872", "সাক্ষ্য ও জেরা", "English"),
    (88, "তামাদি আইন (The Limitation Act)", "1908", "দেওয়ানি", "English"),
    (1454, "ভূমি অপরাধ প্রতিরোধ ও প্রতিকার আইন, ২০২৩", "২০২৩", "ভূমি ও অভিবাসন", "বাংলা"),
    (1131, "বৈদেশিক কর্মসংস্থান ও অভিবাসী আইন, ২০১৩", "২০১৩", "ভূমি ও অভিবাসন", "বাংলা"),
    (302, "প্রবেশন অর্ডিনেন্স (Probation of Offenders Ordinance)", "1960", "ফৌজদারি", "English"),
    (86, "দেওয়ানি কার্যবিধি (The Code of Civil Procedure)", "1908", "দেওয়ানি", "English"),
    (36, "সুনির্দিষ্ট প্রতিকার আইন (Specific Relief Act)", "1877", "দেওয়ানি", "English"),
    (835, "নারী ও শিশু নির্যাতন দমন আইন, ২০০০", "২০০০", "বিশেষ অপরাধ আইন", "বাংলা"),
    (1684, "মানব পাচার ও অভিবাসী চোরাচালান প্রতিরোধ ও দমন আইন, ২০২৬", "২০২৬", "বিশেষ অপরাধ আইন", "বাংলা"),
    (1086, "মানব পাচার প্রতিরোধ ও দমন আইন, ২০১২ (পূর্ববর্তী)", "২০১২", "বিশেষ অপরাধ আইন", "বাংলা"),
    (1276, "মাদকদ্রব্য নিয়ন্ত্রণ আইন, ২০১৮", "২০১৮", "বিশেষ অপরাধ আইন", "বাংলা"),
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}


def fetch_url(url_list, binary=False):
    for url in url_list:
        for attempt in range(3):
            try:
                resp = requests.get(url, headers=HEADERS, timeout=50, verify=False)
                if resp.status_code == 200 and len(resp.content) > 400:
                    if binary:
                        return resp.content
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
                "title": pending_head or f"ধারা {sec_num}",
                "chapter": chapter_label,
                "text": text,
            })
            pending_head = ""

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


def fetch_schedule_pdfs(act_id):
    pdf_urls = set()
    if act_id == 75:
        pdf_urls.add("http://bdlaws.minlaw.gov.bd/upload/act/75-Schedule.pdf")

    details_html = fetch_url([
        f"http://bdlaws.minlaw.gov.bd/act-details-{act_id}.html",
        f"https://bdlaws.minlaw.gov.bd/act-details-{act_id}.html",
    ])
    if details_html:
        soup = BeautifulSoup(details_html, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            link_text = a.get_text(" ", strip=True).lower()
            if ".pdf" in href.lower() and ("schedule" in href.lower() or "schedule" in link_text or "তফসিল" in link_text):
                full_url = urljoin("http://bdlaws.minlaw.gov.bd/", href)
                pdf_urls.add(full_url)

    schedule_sections = []
    for pdf_url in sorted(pdf_urls):
        print(f"  Fetching schedule PDF: {pdf_url}")
        alt_url = pdf_url.replace("http://", "https://") if pdf_url.startswith("http://") else pdf_url.replace("https://", "http://")
        pdf_bytes = fetch_url([pdf_url, alt_url], binary=True)
        if not pdf_bytes:
            print(f"  WARNING: Failed to download {pdf_url}")
            continue

        try:
            reader = PdfReader(BytesIO(pdf_bytes))
            total_pages = len(reader.pages)
            print(f"  -> Extracting {total_pages} schedule pages...")
            step = 2
            for start in range(0, total_pages, step):
                end = min(start + step, total_pages)
                page_texts = []
                for p_idx in range(start, end):
                    txt = reader.pages[p_idx].extract_text() or ""
                    txt = txt.strip()
                    if txt:
                        page_texts.append(f"[পৃষ্ঠা {p_idx + 1}]\n{txt}")
                if page_texts:
                    schedule_sections.append({
                        "sec": f"Schedule ({start + 1}-{end})",
                        "title": f"Schedule / তফসিল — পৃষ্ঠা {start + 1} থেকে {end}",
                        "chapter": "তফসিল / Schedules",
                        "text": "\n\n".join(page_texts),
                    })
        except Exception as exc:
            print(f"  WARNING: PDF parse failed for {pdf_url}: {exc}")

    return schedule_sections


def build_jera_guide():
    sections = [
        {
            "sec": "১",
            "title": "জেরা কী এবং এর আইনি ভিত্তি (সাক্ষ্য আইন ধারা ১৩৭–১৪০)",
            "chapter": "প্রথম অধ্যায়: জেরার মৌলিক ধারণা ও আইন",
            "text": (
                "একটি মামলায় সত্য উদঘাটন এবং সাক্ষীর বক্তব্যের সত্যতা যাচাইয়ের সবচেয়ে শক্তিশালী অস্ত্র হলো জেরা (Cross-Examination)।\n\n"
                "• ধারা ১৩৭ (সাক্ষীর পরীক্ষার ক্রম): যে পক্ষ সাক্ষীকে আহ্বান করে, তার দ্বারা পরীক্ষাকে 'জবানবন্দি' বা প্রধান পরীক্ষা (Examination-in-chief) বলে। এরপর প্রতিপক্ষ কর্তৃক সাক্ষীকে পরীক্ষাকে 'জেরা' (Cross-examination) এবং জেরার পর আহ্বানকারী পক্ষের পুনরায় পরীক্ষাকে 'পুনঃপরীক্ষা' (Re-examination) বলে।\n\n"
                "• ধারা ১৩৮ (পরীক্ষার ক্রম ও পরিধি): প্রথমে প্রধান পরীক্ষা, তারপর প্রতিপক্ষ চাইলে জেরা এবং এরপর পুনঃপরীক্ষা হবে। জেরা কেবল প্রধান পরীক্ষায় উল্লিখিত বিষয়ের মধ্যে সীমাবদ্ধ থাকবে না—মামলার সাথে প্রাসঙ্গিক যেকোনো বিষয়ে জেরা করা যাবে।\n\n"
                "• ধারা ১৩৯ (দলিল উপস্থাপনকারীকে জেরা): কেবল কোনো দলিল দাখিল করার জন্য সমনপ্রাপ্ত ব্যক্তি সাক্ষী নন; যতক্ষণ না তাকে সাক্ষী হিসেবে পরীক্ষা করা হয়, ততক্ষণ তাকে জেরা করা যায় না।\n\n"
                "• ধারা ১৪০ (চরিত্রের সাক্ষী): চরিত্র সম্পর্কিত সাক্ষীকেও জবানবন্দি ও জেরা করা যায়।"
            ),
        },
        {
            "sec": "২",
            "title": "ইঙ্গিতবাহী প্রশ্ন (Leading Questions) ও বৈরী সাক্ষী (ধারা ১৪১–১৫৪)",
            "chapter": "প্রথম অধ্যায়: জেরার মৌলিক ধারণা ও আইন",
            "text": (
                "• ধারা ১৪১ ও ১৪২: যে প্রশ্নের মধ্যেই প্রশ্নকারী তার কাঙ্ক্ষিত উত্তরটি ইঙ্গিত করে দেয় (হ্যাঁ বা না উত্তরের মতো), তাকে ইঙ্গিতবাহী প্রশ্ন বলে। প্রধান পরীক্ষায় বা পুনঃপরীক্ষায় প্রতিপক্ষের আপত্তি থাকলে ইঙ্গিতবাহী প্রশ্ন করা যায় না (অবশ্য স্বীকৃত বা প্রাথমিক বিষয়ে করা যায়)।\n\n"
                "• ধারা ১৪৩ (জেরায় ইঙ্গিতবাহী প্রশ্ন): জেরায় সবসময়ই ইঙ্গিতবাহী প্রশ্ন করা যায়! এটিই জেরার প্রধান কৌশল (যেমন: 'সত্য কি না যে ঘটনার সময় আপনি ঘটনাস্থলে ছিলেন না?')।\n\n"
                "• ধারা ১৪৫ (পূর্ববর্তী লিখিত বিবৃতির সাথে অসঙ্গতি): সাক্ষীর পূর্বের লিখিত বক্তব্য (যেমন পুলিশের ১৬১ জবানবন্দি বা পূর্বের এজাহার) দেখিয়ে তার অসঙ্গতি প্রমাণ করতে চাইলে, লিখিত অংশটি সাক্ষীকে পড়ে শুনিয়ে তার মনোযোগ আকর্ষণ করতে হবে।\n\n"
                "• ধারা ১৪৬ (জেরায় বৈধ প্রশ্ন): সাক্ষীর সত্যবাদিতা যাচাই করতে, সাক্ষী কে ও সমাজে তার অবস্থান কী তা জানতে এবং তার চরিত্রের ওপর আঘাত হেনে তার বিশ্বাসযোগ্যতা নষ্ট করতে জেরায় প্রশ্ন করা যায়।\n\n"
                "• ধারা ১৫১ ও ১৫২: অশালীন, কেলেঙ্কারিপূর্ণ, অপমানজনক বা বিরক্তিকর প্রশ্ন (যা মামলার বিচার্য বিষয়ের সাথে সরাসরি যুক্ত নয়) আদালত নিষিদ্ধ করতে পারেন।\n\n"
                "• ধারা ১৫৪ (বৈরী সাক্ষী / Hostile Witness): নিজের পক্ষের সাক্ষী যদি বিপক্ষে কথা বলে, তবে আদালতের অনুমতি নিয়ে নিজের সাক্ষীকেই প্রতিপক্ষের মতো করে ইঙ্গিতবাহী প্রশ্ন করে জেরা করা যায়।"
            ),
        },
        {
            "sec": "৩",
            "title": "সফল জেরার ১০টি স্বর্ণসূত্র (Golden Rules of Cross-Examination)",
            "chapter": "দ্বিতীয় অধ্যায়: জেরার সর্বজনীন কৌশল",
            "text": (
                "১. উত্তর না জেনে প্রশ্ন করবেন না: যে প্রশ্নের উত্তর কী হতে পারে তা অনুমান করতে পারছেন না, সে প্রশ্ন না করাই ভালো—নইলে উত্তর আপনার মক্কেলের বিপক্ষে যেতে পারে।\n"
                "২. সংক্ষিপ্ত ও সহজ প্রশ্ন করুন: এক প্রশ্নে একটিই তথ্য জিজ্ঞাসা করুন। লম্বা প্রশ্ন করলে সাক্ষী বাঁচার সুযোগ পায়।\n"
                "৩. 'কেন' বা 'কীভাবে' প্রশ্ন এড়িয়ে চলুন: 'কেন' জিজ্ঞাসা করলে সাক্ষী ব্যাখ্যা দেওয়ার ও গল্প বানানোর সুযোগ পায়। সর্বদা 'হ্যাঁ' বা 'না' মূলক প্রশ্ন (Leading Question) করুন।\n"
                "৪. মামলার নথি ও এজাহার/আরজি মুখস্থ রাখুন: তারিখ, সময়, স্থান, দিক (উত্তর-দক্ষিণ) এবং পূর্ববর্তী বক্তব্যের সূক্ষ্ম ভুলগুলো ধরে জেরা করুন।\n"
                "৫. সাক্ষীর সাথে তর্ক করবেন না: সাক্ষী ভুল বললেও তর্ক করে তাকে সতর্ক করবেন না; বরং নথিতে তার ভুল উত্তরটি রেকর্ড হতে দিন—যুক্তিতর্কে (Argument) সেটি কাজে লাগবে।\n"
                "৬. প্রথম থেকেই আক্রমণাত্মক হবেন না: বন্ধুত্বপূর্ণ বা স্বাভাবিক সুরে সাধারণ প্রশ্ন দিয়ে শুরু করে ধীরে ধীরে আসল ফাঁদে (Trap) আনুন।\n"
                "৭. সাক্ষীর বক্তব্য মন দিয়ে শুনুন: অনেক সময় সাক্ষীর অসাবধানী উত্তরেই পরবর্তী সেরা জেরার সূত্র লুকিয়ে থাকে।\n"
                "৮. একই প্রশ্ন বারবার করবেন না: এতে সাক্ষী নিজের ভুল শুধরে নেওয়ার সুযোগ পায়।\n"
                "৯. নিজের ডিফেন্স কেস 'সাজেশন' হিসেবে দিন: প্রতিপক্ষের সাক্ষীকে আপনার পক্ষের মূল দাবি বা ডিফেন্স 'সাজেশন' (Suggestion) আকারে অবশ্যই দিতে হবে (যেমন: 'আমাদের বক্তব্য হলো পূর্ব শত্রুতার জেরে মিথ্যা মামলা করেছেন—সত্য না মিথ্যা?')।\n"
                "১০. সঠিক সময়ে থামতে জানুন: কাঙ্ক্ষিত উত্তর পেয়ে গেলেই 'একটু বেশি' প্রমাণ করতে গিয়ে পরের প্রশ্নে সব নষ্ট করবেন না।"
            ),
        },
        {
            "sec": "৪",
            "title": "ফৌজদারি মামলা: এজাহারকারী (বাদী) ও প্রত্যক্ষদর্শী সাক্ষীকে জেরা",
            "chapter": "তৃতীয় অধ্যায়: ফৌজদারি মামলায় জেরা",
            "text": (
                "ফৌজদারি মামলায় বাদী ও চাক্ষুষ সাক্ষীকে জেরার প্রধান ক্ষেত্রসমূহ:\n\n"
                "ক) বিলম্বে এজাহার দায়ের:\n"
                "• ঘটনার সময়, তারিখ ও ঘটনাস্থল থেকে থানার দূরত্ব কত কিলোমিটার?\n"
                "• ঘটনার পর থানায় যাওয়ার পথে বা ঘটনাস্থলে কাদের সাথে দেখা ও পরামর্শ হয়েছে?\n"
                "• এজাহার কে লিখে দিয়েছে? (অভিযোগ সাজানো কি না তা প্রমাণের জন্য)।\n\n"
                "খ) অন্ধকার বা দৃশ্যমানতা (Visibility):\n"
                "• ঘটনা রাতের বেলায় হলে—তখন অমাবস্যা ছিল নাকি চাঁদনী রাত, বিদ্যুৎ বা আলোর উৎস কী ছিল, আসামিকে কত দূর থেকে চিনেছেন?\n\n"
                "গ) ঘটনার সাথে জড়িত ব্যক্তির অবস্থান ও পরিধেয়:\n"
                "• মারামারির সময় কোন আসামির হাতে কী অস্ত্র ছিল, কে প্রথম আঘাত করেছে, কোন হাতে আঘাত করেছে?\n"
                "• রক্ত মাটিতে পড়েছিল কি না, আহত ব্যক্তির কাপড় পুলিশকে দেওয়া হয়েছে কি না?\n\n"
                "ঘ) পক্ষপাত ও পূর্ব-শত্রুতা:\n"
                "• আসামিপক্ষের সাথে বাদীর বা সাক্ষীর জমি-জমা, নির্বাচন বা পূর্বের কোনো মামলা-মোকদ্দমা নিয়ে বিরোধ আছে কি না?\n"
                "• সাক্ষী কি বাদীর নিকটাত্মীয়, প্রতিবেশী নাকি ভাড়াটিয়া/স্বার্থান্বেষী সাক্ষী?"
            ),
        },
        {
            "sec": "৫",
            "title": "তদন্তকারী কর্মকর্তা (I.O.) ও জব্দ তালিকার সাক্ষীকে জেরা",
            "chapter": "তৃতীয় অধ্যায়: ফৌজদারি মামলায় জেরা",
            "text": (
                "১. জব্দ তালিকার (Seizure List) সাক্ষীকে জেরা:\n"
                "• জব্দ করার সময় আপনি সেখানে কেন উপস্থিত ছিলেন? আপনি কি সাদা কাগজে স্বাক্ষর করেছেন?\n"
                "• জব্দকৃত আলামত সিলগালা করা হয়েছিল কি না এবং লেবেলে আপনার স্বাক্ষর আছে কি না?\n"
                "• আপনার সামনে আলামত ওজন বা পরিমাপ করা হয়েছিল কি না?\n\n"
                "২. তদন্তকারী কর্মকর্তাকে (I.O.) জেরা:\n"
                "• ঘটনাস্থলের খসড়া মানচিত্র (Sketch Map) ও সূচিপত্র (Index)-এ আশেপাশের নিরপেক্ষ সাক্ষীদের বাড়ি দেখানো হয়েছে কি না?\n"
                "• সাক্ষীরা ধারা ১৬১ অনুযায়ী জবানবন্দিতে যে কথাগুলো বলেননি, কিন্তু আদালতে এসে নতুন করে বলেছেন (Omission & Contradiction), সেগুলো আইও-কে জিজ্ঞাসা করে নিশ্চিত করতে হবে—'অমুক সাক্ষী আপনার নিকট এই মর্মে কোনো জবানবন্দি দেয় নাই যে...'।\n"
                "• রক্তমাখা কাপড়, অস্ত্র বা আলামত ফরেনসিক/রাসায়নিক পরীক্ষার জন্য পাঠানো হয়েছিল কি না এবং কতদিন পর পাঠানো হয়েছে?\n"
                "• নির্ধারিত সময়ের মধ্যে তদন্ত শেষ না হওয়ার কারণ ও কেস ডায়েরির (CD) ধারাবাহিকতা।"
            ),
        },
        {
            "sec": "৬",
            "title": "মেডিকেল অফিসার (ডাক্তার)-কে জেরার কৌশল",
            "chapter": "তৃতীয় অধ্যায়: ফৌজদারি মামলায় জেরা",
            "text": (
                "ডাক্তারি সনদ (Injury Report) বা ময়নাতদন্ত রিপোর্ট (Post-Mortem Report)-এর ওপর জেরার পয়েন্ট:\n\n"
                "• আঘাতের ধরন (Nature of Injury): আঘাতটি ধারালো অস্ত্রের (Incised/Sharp cutting) নাকি ভোঁতা অস্ত্রের (Blunt weapon)?\n"
                "• আঘাতের বয়স (Age of Injury): আঘাতটি কত ঘণ্টা পূর্বে সংঘটিত হয়েছে—তা কি মামলার সময়ের সাথে মেলে?\n"
                "• বিকল্প সম্ভাবনা: ডাক্তারকে সাজেশন বা প্রশ্ন করতে হয়—'এই ধরনের আঘাত পড়ে গিয়ে শক্ত কোনো বস্তুর সাথে ধাক্কা লেগেও হতে পারে কি না?' অথবা 'এটি Self-inflicted (নিজের দ্বারা সৃষ্ট) আঘাত হতে পারে কি না?'\n"
                "• ময়নাতদন্তে: মৃত্যুর সম্ভাব্য সময়, পাকস্থলীতে হজম না হওয়া খাবারের অবস্থা (যার মাধ্যমে শেষ খাবার খাওয়ার সময় ও মৃত্যুর সময় বোঝা যায়) এবং ভিসেরা রিপোর্ট।"
            ),
        },
        {
            "sec": "৭",
            "title": "মাদকদ্রব্য ও নারী-শিশু নির্যাতন মামলায় বিশেষ জেরা",
            "chapter": "চতুর্থ অধ্যায়: বিশেষ আইনের মামলায় জেরা",
            "text": (
                "ক) মাদকদ্রব্য নিয়ন্ত্রণ আইনের মামলায়:\n"
                "• মাদকদ্রব্য নিয়ন্ত্রণ আইন, ২০১৮-এর ধারা ২২ ও ২৩ অনুযায়ী তল্লাশির পূর্বে দুইজন নিরপেক্ষ স্থানীয় সাক্ষী নেওয়া হয়েছিল কি না?\n"
                "• উদ্ধারকৃত মাদক ওজন করার যন্ত্র কোথা থেকে আনা হয়েছিল? নমুনা (Sample) সবার সামনে আলাদা করে সিলগালা হয়েছে কি না?\n"
                "• ফৌজদারি কার্যবিধির ১০৩ ধারা মেনে তল্লাশি হয়েছে কি না?\n"
                "• থানায় জিডি ও মালখানা রেজিস্টারে এন্ট্রি, এবং আসামির শরীর বা পকেট থেকে নাকি খোলা/যৌথ দখলীয় স্থান থেকে মাদক উদ্ধার হয়েছে?\n\n"
                "খ) নারী ও শিশু নির্যাতন দমন আইনের মামলায়:\n"
                "• ধর্ষণের অভিযোগে: ভিকটিমের কাপড় ও ডিএনএ নমুনা সময়মতো সংগ্রহ করে ফরেনসিক ল্যাবে পাঠানো হয়েছে কি না, মেডিকেল রিপোর্টে জোরপূর্বক ধর্ষণের কোনো চিহ্ন বা ক্ষত (Mark of violence) পাওয়া গেছে কি না?\n"
                "• যৌতুকের অভিযোগে: বিবাহের সময় বা পরবর্তীতে কবে, কোথায়, কার সামনে যৌতুক দাবি করা হয়েছিল—সাক্ষীদের বক্তব্যে তার মিল আছে কি না? পূর্বের কোনো পারিবারিক মামলা বা তালাক সংক্রান্ত বিরোধের জেরে মামলা কি না?"
            ),
        },
        {
            "sec": "৮",
            "title": "দেওয়ানি মামলায় জেরার কৌশল (স্বত্ব, দখল, দলিল বাতিল ও চুক্তি)",
            "chapter": "পঞ্চম অধ্যায়: দেওয়ানি মামলায় জেরা",
            "text": (
                "দেওয়ানি মোকদ্দমা দলিল ও দখলের প্রমাণের ওপর নির্ভর করে। জেরার প্রধান ক্ষেত্রসমূহ:\n\n"
                "১. চৌহদ্দি ও দখল যাচাই: সাক্ষী নালিশি জমির দাগ নম্বর, খতিয়ান নম্বর, মোট পরিমাণ এবং উত্তর-দক্ষিণ-পূর্ব-পশ্চিমের সঠিক চৌহদ্দি (সীমানা) বলতে পারে কি না? জমিতে কে ঘর তুলেছে, কে চাষাবাদ করে, খাজনা কে দেয়?\n"
                "২. মালিকানার ধারাবাহিকতা (Chain of Title): সিএস (CS), এসএ (SA), আরএস (RS) বা বিএস (BS) খতিয়ান ও মূল বায়া দলিলের মিল আছে কি না?\n"
                "৩. দলিল সম্পাদন ও রেজিস্ট্রি (জাল বা প্রতারণামূলক দলিল হলে): দলিল লেখক, শনাক্তকারী ও সাক্ষীরা দলিল সম্পাদনের সময় উপস্থিত ছিলেন কি না? পণমূল্য (Consideration) কার সামনে, কোথায় ও কীভাবে পরিশোধ করা হয়েছিল?\n"
                "৪. তামাদি (Limitation) প্রশ্ন: বাদী কবে বেদখল হয়েছেন বা দলিল জাল হওয়ার কথা প্রথম কবে জেনেছেন—তা প্রমাণ করে মোকদ্দমা তামাদি দোষে বারিত কি না তা বের করা।\n"
                "৫. সাক্ষীর বয়স ও স্মৃতিশক্তি: যে ঘটনার সাক্ষ্য দিচ্ছেন, সেই সময় সাক্ষীর বয়স কত ছিল?"
            ),
        },
    ]

    return {
        "id": "jera_guide",
        "title": "জেরা (Cross-Examination): আইন, কৌশল ও নমুনা প্রশ্ন",
        "year": "গাইড",
        "category": "সাক্ষ্য ও জেরা",
        "lang": "বাংলা",
        "sections": sections,
    }


def main():
    os.makedirs("www/data", exist_ok=True)
    index_list = []

    for act_id, title, year, category, lang in ACTS:
        print(f"Fetching {title} (act-{act_id})...")
        html = fetch_url([
            f"http://bdlaws.minlaw.gov.bd/act-print-{act_id}.html",
            f"https://bdlaws.minlaw.gov.bd/act-print-{act_id}.html",
        ])
        if not html:
            print(f"  WARNING: Could not fetch act-{act_id}, skipping.")
            continue

        sections = parse_act(html)
        print(f"  -> Extracted {len(sections)} main sections.")

        # Attach Schedules (especially CrPC Schedules & any PDF schedules)
        sched_sections = fetch_schedule_pdfs(act_id)
        if sched_sections:
            sections.extend(sched_sections)
            print(f"  -> Added {len(sched_sections)} schedule blocks.")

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
        time.sleep(0.4)

    # Add Book 14: জেরা গাইড
    jera_book = build_jera_guide()
    with open("www/data/jera_guide.json", "w", encoding="utf-8") as f:
        json.dump(jera_book, f, ensure_ascii=False)

    index_list.append({
        "id": jera_book["id"],
        "title": jera_book["title"],
        "year": jera_book["year"],
        "category": jera_book["category"],
        "lang": jera_book["lang"],
        "count": len(jera_book["sections"]),
        "file": "data/jera_guide.json",
    })

    if len(index_list) <= 1:
        raise RuntimeError("Could not fetch statutory acts from bdlaws.minlaw.gov.bd!")

    with open("www/data/index.json", "w", encoding="utf-8") as f:
        json.dump(index_list, f, ensure_ascii=False)

    print(f"Successfully built offline database with {len(index_list)} complete books.")


if __name__ == "__main__":
    main()
