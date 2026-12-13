"""Image tools: search_image (text -> images) and image_search (image -> similar images)."""
import os
from typing import Annotated, List, Literal, Optional

from fastmcp import Context, FastMCP
from pydantic import Field

from open_search_batalion.core.image.reverse import decode_base64, reverse_search
from open_search_batalion.core.image.search import search_images
from open_search_batalion.core.image.similarity import label
from open_search_batalion.logging.logger import logger

_MAX_B64 = 14_000_000  # ~10 MB of image


def _sources_block(sources: dict) -> str:
    return "\n".join(f"- {'✅' if str(v).startswith('ok') else '⚠️'} **{k}**: {v}" for k, v in sources.items())


def format_search_image(res: dict) -> str:
    imgs: List = res["images"]
    out = f"# 🖼️ Image Search: *{res['query']}*\n\n**Results:** {len(imgs)} (candidates {res['found_before_filter']}, {res['seconds']}s)\n\n"
    out += _sources_block(res["sources"]) + "\n\n---\n\n"
    if not imgs:
        out += ("**Tidak ada gambar.** Lihat status sumber di atas (IP server mungkin diblokir/captcha). "
                "Coba query lebih umum atau longgarkan filter (image_type, size, min_width).\n\n")
    for i, c in enumerate(imgs, 1):
        dims = f"{c.width}×{c.height}" if c.width else "ukuran ?"
        out += f"### {i}. {c.title or '(tanpa judul)'}\n\n"
        out += f"![{c.title or 'image'}]({c.thumbnail_url or c.image_url})\n\n"
        out += f"- **Image URL:** {c.image_url}\n"
        out += f"- **Format/ukuran:** {(c.ext or '?').upper()} · {dims}\n"
        if c.source_url:
            out += f"- **Halaman sumber:** {c.source_url}\n"
        if c.license:
            out += f"- **Lisensi:** {c.license}" + (f" · oleh {c.creator}" if c.creator else "") + "\n"
        flag = {"ok": "✅ tautan diverifikasi", "blocked": "⚠️ server menolak hotlink (mungkin tetap terbuka di browser)"}.get(c.verified, "tautan belum diverifikasi")
        out += f"- **Sumber:** {', '.join(c.engines or [c.engine])} · {flag} · skor {c.score}\n\n---\n\n"
    return out.strip()


def format_reverse(res: dict, min_similarity: float) -> str:
    imgs = res["images"]
    out = "# 🔎 Reverse Image Search\n\n"
    qi = res.get("query_image")
    if qi:
        out += f"Gambar acuan: {qi['width']}×{qi['height']}{' (transparan)' if qi['transparent'] else ''}\n\n"
    out += f"**Cocok:** {len(imgs)} (kandidat {res['candidates']}, dinilai {res['scored']}, "
    out += f"ambang {min_similarity}, {res['seconds']}s)\n\n"
    if res.get("hint"):
        out += f"Petunjuk teks yang dipakai: `{res['hint']}` ({res['hint_source']})\n\n"
    out += _sources_block(res["sources"]) + "\n"
    for n in res.get("notes", []):
        out += f"- ⚠️ {n}\n"
    out += "\n---\n\n"
    if not imgs:
        out += ("**Tidak ada gambar yang cukup mirip.** Mesin reverse-image sering diblokir di IP server. "
                "Beri `description` (deskripsi singkat isi gambar, mis. \"logo Meta AI biru\") agar pencarian teks "
                "mencari kandidat, lalu kandidat dinilai kemiripan pikselnya dengan gambar acuan.\n\n")
    for i, c in enumerate(imgs, 1):
        dims = f"{c.width}×{c.height}" if c.width else ""
        out += f"### {i}. {c.title or '(tanpa judul)'} — {int(c.similarity * 100)}% ({label(c.similarity)})\n\n"
        out += f"![{c.title or 'image'}]({c.thumbnail_url or c.image_url})\n\n"
        out += f"- **Image URL:** {c.image_url}\n"
        if c.source_url:
            out += f"- **Halaman sumber:** {c.source_url}\n"
        out += f"- **Sumber:** {', '.join(c.engines or [c.engine])}" + (f" · {dims}" if dims else "") + "\n\n---\n\n"
    return out.strip()


def register_image_tools(mcp: FastMCP):
    @mcp.tool(
        name="search_image",
        description=(
            "TEXT -> IMAGES. Find images that match a text description (e.g. 'Meta AI official logo PNG'). "
            "Searches Bing Images, DuckDuckGo Images, Openverse and Wikimedia Commons, merges and ranks by "
            "relevance, checks that links are alive, and returns direct image URLs with size, format, source page "
            "and license. Use this when the user gives WORDS. If the user gives an IMAGE, use image_search instead."
        ),
        tags={"image", "search", "images"},
        annotations={"title": "Search Images (text)", "readOnlyHint": True, "openWorldHint": True,
                     "destructiveHint": False, "idempotentHint": False},
        timeout=45.0,
    )
    async def search_image(
        ctx: Context,
        query: Annotated[str, Field(description="What to look for, e.g. 'Meta AI official logo PNG transparent'", min_length=2, max_length=300)],
        num_results: Annotated[int, Field(description="How many images to return", ge=1, le=30)] = 10,
        image_type: Annotated[Literal["any", "photo", "png", "jpg", "gif", "svg", "transparent", "clipart", "line_drawing"],
                              Field(description="Type/format filter (png/jpg/gif/svg by file extension)")] = "any",
        size: Annotated[Literal["any", "large", "medium", "small", "wallpaper"], Field(description="Size filter")] = "any",
        min_width: Annotated[int, Field(description="Minimum width in pixels (0 = no limit)", ge=0, le=10000)] = 0,
        min_height: Annotated[int, Field(description="Minimum height in pixels (0 = no limit)", ge=0, le=10000)] = 0,
        safe_search: Annotated[bool, Field(description="Filter adult content")] = True,
        free_license_only: Annotated[bool, Field(description="Only openly licensed images (Openverse/Wikimedia Commons)")] = False,
        verify_links: Annotated[bool, Field(description="Check that each image URL is alive (recommended)")] = True,
    ) -> str:
        from open_search_batalion.core.security.security import InputValidator

        ok, cleaned = InputValidator().validate_search_query(query)
        if not ok:
            await ctx.error(f"Query validation failed: {cleaned}")
            return f"❌ **Error:** {cleaned}"
        await ctx.info(f"🖼️ Searching images: {cleaned}")
        try:
            res = await search_images(cleaned, num_results, image_type, size, min_width, min_height, safe_search,
                                      verify_links, free_license_only)
        except Exception as e:
            logger.error("search_image failed: %s", e)
            return f"❌ **Error:** image search failed: {e}"
        return format_search_image(res)

    @mcp.tool(
        name="image_search",
        description=(
            "IMAGE -> SIMILAR IMAGES (reverse image search). Given an image the user showed, find the same or "
            "visually similar images on the web. Provide ONE of: image_url (public link to the image, best), "
            "image_base64 (raw base64 or data: URI), or image_path (server-local file, only if enabled). "
            "STRONGLY recommended: also pass `description` = a short caption of what the image shows "
            "(you can see it: e.g. 'blue Meta AI logo on white background'); candidates are found by text and "
            "then ranked by real pixel similarity to the user's image. Returns matches with a similarity %. "
            "If the user gives only WORDS, use search_image instead."
        ),
        tags={"image", "reverse", "similar", "search"},
        annotations={"title": "Reverse Image Search", "readOnlyHint": True, "openWorldHint": True,
                     "destructiveHint": False, "idempotentHint": False},
        timeout=60.0,
    )
    async def image_search(
        ctx: Context,
        image_url: Annotated[Optional[str], Field(description="Public http(s) URL of the reference image")] = None,
        image_base64: Annotated[Optional[str], Field(description="Reference image as base64 or data: URI (max ~10 MB)")] = None,
        image_path: Annotated[Optional[str], Field(description="Local file path on the server (needs OSB_ALLOW_LOCAL_IMAGES=1)")] = None,
        description: Annotated[Optional[str], Field(description="Short caption of what the reference image shows; greatly improves results", max_length=300)] = None,
        num_results: Annotated[int, Field(description="How many similar images to return", ge=1, le=30)] = 10,
        min_similarity: Annotated[float, Field(description="0-1; drop matches below this visual similarity (0.45 = 'similar')", ge=0.0, le=1.0)] = 0.45,
        use_ocr: Annotated[bool, Field(description="Read text inside the image to guess a search query (slow, optional)")] = False,
        safe_search: Annotated[bool, Field(description="Filter adult content")] = True,
    ) -> str:
        from open_search_batalion.core.image.net import FetchError, fetch_bytes

        provided = [x for x in (image_url, image_base64, image_path) if x]
        if not provided:
            return "❌ **Error:** berikan salah satu: image_url, image_base64, atau image_path."
        try:
            if image_url:
                await ctx.info("⬇️ Mengunduh gambar acuan")
                data, _ = await fetch_bytes(image_url, timeout=8)
            elif image_base64:
                if len(image_base64) > _MAX_B64:
                    return "❌ **Error:** image_base64 terlalu besar (maks ~10 MB). Gunakan image_url."
                data = decode_base64(image_base64)
            else:
                if os.getenv("OSB_ALLOW_LOCAL_IMAGES") != "1":
                    return "❌ **Error:** image_path dinonaktifkan. Set OSB_ALLOW_LOCAL_IMAGES=1 di server atau pakai image_url."
                root = os.path.realpath(os.getenv("OSB_IMAGE_DIR", "/tmp"))
                real = os.path.realpath(image_path)
                if not (real == root or real.startswith(root + os.sep)):
                    return f"❌ **Error:** image_path harus berada di dalam {root} (OSB_IMAGE_DIR)."
                if os.path.getsize(real) > 10_000_000:
                    return "❌ **Error:** file terlalu besar (maks 10 MB)."
                with open(real, "rb") as fh:
                    data = fh.read()
        except FetchError as e:
            return f"❌ **Error:** gagal mengambil gambar acuan: {e}"
        except Exception as e:
            return f"❌ **Error:** gambar acuan tidak bisa dibaca: {type(e).__name__}"

        await ctx.info("🔎 Mencari gambar yang mirip")
        try:
            res = await reverse_search(data, image_url, (description or "").strip(), num_results, min_similarity,
                                       safe_search, use_ocr)
        except Exception as e:
            logger.error("image_search failed: %s", e)
            return f"❌ **Error:** file bukan gambar yang valid atau pencarian gagal: {type(e).__name__}: {e}"
        return format_reverse(res, min_similarity)
