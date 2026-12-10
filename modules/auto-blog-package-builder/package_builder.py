"""주제 하나로 네이버/티스토리 원고, 이미지, 피드 카드를 만들어 저장한다."""

import html
import json
import re
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import IMAGES_DIR, settings
from app.models import Post, PostStatus
from app.seo.playbook import score_naver_package
from app.services.content_generator import generate_dual_copy, markdown_to_html
from app.services.image_composer import compose_feed_card
from app.services.image_generator import generate_scene


def _esc(text: str) -> str:
    return html.escape(text or "")


def _rich(text: str) -> str:
    """**단어**는 굵게, [문구](주소)는 본문 링크로 둔다."""
    parts = re.split(r"(\*\*.+?\*\*|\[[^\[\]]+\]\(https?://[^)\s]+\))", text or "")
    rendered = []
    for part in parts:
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            rendered.append(f"<b>{_esc(part[2:-2])}</b>")
            continue
        link = re.fullmatch(r"\[([^\[\]]+)\]\((https?://[^)\s]+)\)", part)
        if link:
            rendered.append(f'<a href="{html.escape(link.group(2), quote=True)}">{_esc(link.group(1))}</a>')
            continue
        rendered.append(_esc(part))
    return "".join(rendered)


def _p(text: str) -> str:
    return f"<p>{_rich(text)}</p>"


def _quote_slogan(line: str) -> str:
    return (
        '<p style="text-align:center">'
        f'<span style="font-size:22px"><b>{_rich(line)}</b></span></p>'
    )


def _quote_body(line: str) -> str:
    return f'<p style="text-align:center">{_rich(line)}</p>'


def _quote_block(slogan: str, body: list[str]) -> dict:
    inner = ""
    if slogan:
        inner += _quote_slogan(slogan)
    inner += "".join(_quote_body(line) for line in body if line)
    return {
        "type": "html",
        "html": f"<blockquote>{inner}</blockquote>",
        "text": "\n".join([slogan, *body]),
    }


def build_naver_blocks(copy: dict, image_rels: list[str]) -> list[dict]:
    blocks: list[dict] = []
    for paragraph in copy.get("hook_paragraphs") or []:
        blocks.append({"type": "html", "html": _p(paragraph), "text": paragraph})
    if copy.get("answer_sentence"):
        blocks.append(
            {
                "type": "html",
                "html": f"<p><b>{_esc(copy['answer_sentence'])}</b></p>",
                "text": copy["answer_sentence"],
            }
        )
    for paragraph in copy.get("after_answer") or []:
        blocks.append({"type": "html", "html": _p(paragraph), "text": paragraph})
    blocks.append({"type": "html", "html": "<hr>", "text": ""})

    sections = copy.get("sections") or []
    for index, section in enumerate(sections):
        heading = section.get("heading") or ""
        blocks.append(
            {
                "type": "html",
                "html": f"<p><b>{_esc(heading)}</b></p>",
                "text": heading,
            }
        )
        if index < len(image_rels):
            blocks.append(
                {
                    "type": "image",
                    "rel": image_rels[index],
                    "alt": section.get("image_alt") or heading,
                }
            )
        leads = section.get("lead_paragraphs") or []
        if not leads and section.get("lead"):
            leads = [section["lead"]]
        for paragraph in leads:
            blocks.append({"type": "html", "html": _p(paragraph), "text": paragraph})
        quote_title = (section.get("quote_title") or "").strip()
        quote_line = (section.get("quote_line") or "").strip()
        quote_body = list(section.get("quote_body") or [])
        extra_lines = list(section.get("quote_lines") or [])
        if quote_line and quote_line in extra_lines:
            extra_lines = [line for line in extra_lines if line != quote_line]
        slogan = quote_line or quote_title
        body_lines = quote_body or extra_lines
        if not body_lines and quote_title and quote_line:
            body_lines = [quote_title]
        if slogan or body_lines:
            if copy.get("quote_style") == "compact":
                if slogan:
                    blocks.append({"type": "html", "html": f"<p><b>{_esc(slogan)}</b></p>", "text": slogan})
                for line in body_lines:
                    blocks.append({"type": "html", "html": _p(line), "text": line})
            elif copy.get("quote_style") != "none":
                blocks.append(_quote_block(slogan, body_lines))
        blocks.append({"type": "html", "html": "<hr>", "text": ""})
    outro = copy.get("outro") or []
    if isinstance(outro, str):
        outro = [outro]
    for paragraph in outro:
        blocks.append({"type": "html", "html": _p(paragraph), "text": paragraph})
    for paragraph in copy.get("cta_paragraphs") or []:
        blocks.append({"type": "html", "html": _p(paragraph), "text": paragraph})
    if copy.get("cta"):
        blocks.append({"type": "html", "html": _p(copy["cta"]), "text": copy["cta"]})
    return blocks


def build_tistory_blocks(copy: dict, image_rels: list[str]) -> tuple[list[dict], str]:
    sections = copy.get("sections") or []
    toc_items = "".join(f"<li>{_esc(s.get('heading') or '')}</li>" for s in sections)
    if copy.get("conclusion_heading"):
        toc_items += f"<li>{_esc(copy['conclusion_heading'])}</li>"
    blocks: list[dict] = [
        {"type": "html", "html": f"<h2>목차</h2><ul>{toc_items}</ul>", "text": "목차"},
        {"type": "html", "html": f"<h1>{_esc(copy.get('title') or '')}</h1>", "text": copy.get("title") or ""},
        {"type": "html", "html": markdown_to_html(copy.get("intro") or ""), "text": copy.get("intro") or ""},
    ]
    md_parts = ["## 목차", *(f"- {s.get('heading')}" for s in sections), "", copy.get("intro") or ""]
    for index, section in enumerate(sections):
        heading = section.get("heading") or ""
        blocks.append({"type": "html", "html": f"<h2>{_esc(heading)}</h2>", "text": heading})
        if index < len(image_rels):
            blocks.append({"type": "image", "rel": image_rels[index], "alt": heading})
        body_md = section.get("body_md") or ""
        extra_md = section.get("extra_md") or ""
        blocks.append({"type": "html", "html": markdown_to_html(body_md + "\n\n" + extra_md), "text": body_md})
        md_parts.append(f"## {heading}\n\n{body_md}\n\n{extra_md}")
    if copy.get("conclusion"):
        heading = copy.get("conclusion_heading") or "결론"
        blocks.append({"type": "html", "html": f"<h2>{_esc(heading)}</h2>", "text": heading})
        blocks.append({"type": "html", "html": markdown_to_html(copy["conclusion"]), "text": copy["conclusion"]})
        md_parts.append(f"## {heading}\n\n{copy['conclusion']}")
    return blocks, "\n\n".join(md_parts)


def naver_preview_md(copy: dict) -> str:
    lines = list(copy.get("hook_paragraphs") or [])
    if copy.get("answer_sentence"):
        lines.append(f"**{copy['answer_sentence']}**")
    for section in copy.get("sections") or []:
        lines.append(f"## {section.get('heading')}")
        lines.extend(section.get("lead_paragraphs") or [section.get("lead") or ""])
        if section.get("quote_title"):
            lines.append(f"> {section['quote_title']}")
        quote_line = (section.get("quote_line") or "").strip()
        quoted = list(section.get("quote_body") or section.get("quote_lines") or [])
        if quote_line and quote_line not in quoted:
            quoted = [quote_line, *quoted]
        lines.extend(f"> {line}" for line in quoted)
    outro = copy.get("outro") or []
    if isinstance(outro, str):
        outro = [outro]
    lines.extend(outro)
    if copy.get("cta"):
        lines.append(copy["cta"])
    return "\n\n".join(lines)


def create_package(db: Session, topic: str, keywords: str = "") -> Post:
    post = Post(topic=topic, status=PostStatus.DRAFT, category_naver="경제와 재테크", category_tistory="경제·재테크·금융")
    db.add(post)
    db.commit()
    db.refresh(post)

    folder = IMAGES_DIR / str(post.id)
    folder.mkdir(parents=True, exist_ok=True)

    copy = generate_dual_copy(topic, keywords)
    naver = copy["naver"]
    tistory = copy["tistory"]
    naver["keyword"] = copy.get("keyword") or keywords or topic

    image_notes: list[str] = []
    section_rels: list[str] = []
    for index, section in enumerate(naver.get("sections") or []):
        dest = IMAGES_DIR / f"{post.id}/section-{index + 1}.png"
        source = generate_scene(section.get("image_prompt") or topic, dest, section.get("heading") or topic, kind="section")
        rel = f"{post.id}/section-{index + 1}.jpg"
        section_rels.append(rel)
        image_notes.append(f"섹션 {index + 1} 이미지: {source}")

    bg_rel = f"{post.id}/bg.png"
    bg_source = generate_scene(
        copy.get("thumbnail_prompt") or topic, IMAGES_DIR / bg_rel, naver.get("title") or topic, kind="thumb"
    )
    feed_rel = f"{post.id}/feed.jpg"
    compose_feed_card(
        IMAGES_DIR / bg_rel,
        IMAGES_DIR / feed_rel,
        naver.get("category") or "경제와 재테크",
        naver.get("title") or topic,
        settings.brand_name,
    )
    image_notes.append(f"피드 카드 배경: {bg_source}")

    naver_blocks = build_naver_blocks(naver, section_rels)
    naver_blocks = _inject_feed_card(naver_blocks, feed_rel, naver.get("title") or "")

    tistory_blocks, tistory_md = build_tistory_blocks(tistory, section_rels)
    score, notes = score_naver_package(naver, len(section_rels))
    notes = notes + image_notes

    preview = naver_preview_md(naver)
    package = {
        "keyword": naver["keyword"],
        "thumbnail_rel": feed_rel,
        "naver": {
            "title": naver.get("title") or "",
            "category": naver.get("category") or "경제와 재테크",
            "tags": naver.get("tags") or [],
            "blocks": naver_blocks,
        },
        "tistory": {
            "title": tistory.get("title") or "",
            "category": tistory.get("category") or "경제·재테크·금융",
            "tags": tistory.get("tags") or [],
            "blocks": tistory_blocks,
        },
    }

    post.title = package["naver"]["title"]
    post.title_tistory = package["tistory"]["title"]
    post.content_md = preview
    post.content_html = markdown_to_html(preview)
    post.tags = ", ".join(package["naver"]["tags"])
    post.category_naver = package["naver"]["category"]
    post.category_tistory = package["tistory"]["category"]
    post.package_json = json.dumps(package, ensure_ascii=False)
    post.seo_score = score
    post.seo_notes = "\n".join(notes)
    post.status = PostStatus.READY
    # tistory markdown preview kept inside notes length; full md is in blocks
    _ = tistory_md
    db.commit()
    db.refresh(post)
    return post


def _inject_feed_card(blocks: list[dict], feed_rel: str, title: str) -> list[dict]:
    """구분선 바로 뒤에 피드 카드를 넣어 첫 이미지가 홈 카드와 같게 한다."""
    inserted = False
    result: list[dict] = []
    for block in blocks:
        result.append(block)
        if not inserted and block.get("html") == "<hr>":
            result.append({"type": "image", "rel": feed_rel, "alt": title})
            inserted = True
    if not inserted:
        result.insert(0, {"type": "image", "rel": feed_rel, "alt": title})
    return result


def load_platform(post: Post, platform: str) -> tuple[str, str, str, list[dict]]:
    package = json.loads(post.package_json or "{}")
    side = package.get(platform) or {}
    if platform == "tistory":
        title = side.get("title") or post.title_tistory or post.title
        category = side.get("category") or post.category_tistory
    else:
        title = side.get("title") or post.title
        category = side.get("category") or post.category_naver
    tags = side.get("tags") or []
    tag_text = ", ".join(tags) if tags else post.tags
    blocks = []
    for block in side.get("blocks") or []:
        item = dict(block)
        if item.get("type") == "image" and item.get("rel"):
            item["path"] = str(IMAGES_DIR / item["rel"])
        blocks.append(item)
    return title, tag_text, category, blocks


def media_url(rel: str) -> str:
    return "/media/" + rel.replace("\\", "/")


def serialize_post(post: Post) -> dict:
    package = {}
    try:
        package = json.loads(post.package_json or "{}")
    except json.JSONDecodeError:
        package = {}
    images = []
    thumb = package.get("thumbnail_rel") or ""
    if thumb and (IMAGES_DIR / thumb).exists():
        images.append({"role": "feed", "url": media_url(thumb)})
    for block in (package.get("naver") or {}).get("blocks") or []:
        if block.get("type") == "image" and block.get("rel") and block["rel"] != thumb:
            path = IMAGES_DIR / block["rel"]
            if path.exists() and not any(i["url"].endswith(block["rel"].replace("\\", "/")) for i in images):
                images.append({"role": "section", "url": media_url(block["rel"]), "alt": block.get("alt") or ""})
    return {
        "id": post.id,
        "topic": post.topic,
        "title": post.title,
        "title_tistory": post.title_tistory,
        "content_md": post.content_md,
        "content_html": post.content_html,
        "tags": post.tags,
        "category_naver": post.category_naver,
        "category_tistory": post.category_tistory,
        "status": post.status.value if hasattr(post.status, "value") else post.status,
        "seo_score": post.seo_score,
        "seo_notes": post.seo_notes,
        "images": images,
        "created_at": post.created_at.isoformat() if post.created_at else None,
        "updated_at": post.updated_at.isoformat() if post.updated_at else None,
    }


def resolve_image(rel: str) -> Path:
    return IMAGES_DIR / rel
