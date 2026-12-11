import html
import re
from email.message import EmailMessage

_HEBREW_RE = re.compile(r"[\u0590-\u05FF]")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_CODE_RE = re.compile(r"`([^`]+)`")
_URL_RE = re.compile(r"(https?://[^\s<>&\"']+)")
_BULLET_RE = re.compile(r"^\s*[-*•]\s+(.*)$")
_ORDERED_RE = re.compile(r"^\s*(\d+)\.\s+(.*)$")
_HEADING_RE = re.compile(r"^\s*#{1,3}\s+(.*)$")


def _format_inline_markdown(raw_text: str) -> str:
    """Escape HTML and convert **bold**, `code`, and URLs into Gmail-safe inline HTML."""
    escaped = html.escape(raw_text)
    escaped = _CODE_RE.sub(
        r'<code style="background:#eef2ff;color:#3730a3;padding:2px 6px;border-radius:4px;'
        r'font-family:Consolas,monospace;font-size:13px;direction:ltr;unicode-bidi:embed;">\1</code>',
        escaped,
    )
    escaped = _BOLD_RE.sub(r'<strong style="color:#0f172a;font-weight:700;">\1</strong>', escaped)
    escaped = _URL_RE.sub(
        r'<a href="\1" style="color:#4f46e5;text-decoration:underline;word-break:break-all;">\1</a>',
        escaped,
    )
    return escaped


def markdown_to_email_html(body: str, is_rtl: bool = True) -> str:
    """Convert plain/Markdown text into clean inline-CSS HTML blocks for Gmail & Outlook."""
    align = "right" if is_rtl else "left"
    list_pad = "padding:0 20px 0 0;" if is_rtl else "padding:0 0 0 20px;"
    blocks: list[str] = []
    list_items: list[str] = []
    list_tag: str | None = None

    def _flush_list() -> None:
        nonlocal list_items, list_tag
        if list_items and list_tag:
            items_html = "".join(list_items)
            blocks.append(
                f'<{list_tag} style="margin:8px 0 14px 0;{list_pad}color:#334155;'
                f'font-size:15px;line-height:1.7;text-align:{align};">{items_html}</{list_tag}>'
            )
        list_items = []
        list_tag = None

    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            _flush_list()
            continue
        if line in ("---", "***", "___"):
            _flush_list()
            blocks.append('<hr style="border:none;border-top:1px solid #e2e8f0;margin:16px 0;" />')
            continue

        h_match = _HEADING_RE.match(line)
        if h_match:
            _flush_list()
            heading = _format_inline_markdown(h_match.group(1))
            blocks.append(
                f'<h3 style="margin:18px 0 8px 0;padding-bottom:6px;border-bottom:2px solid #e0e7ff;'
                f'color:#1e3a8a;font-size:16px;font-weight:700;text-align:{align};">{heading}</h3>'
            )
            continue

        b_match = _BULLET_RE.match(raw_line)
        if b_match:
            if list_tag != "ul":
                _flush_list()
                list_tag = "ul"
            list_items.append(
                f'<li style="margin:4px 0;">{_format_inline_markdown(b_match.group(1))}</li>'
            )
            continue

        o_match = _ORDERED_RE.match(raw_line)
        if o_match:
            if list_tag != "ol":
                _flush_list()
                list_tag = "ol"
            list_items.append(
                f'<li style="margin:5px 0;">{_format_inline_markdown(o_match.group(2))}</li>'
            )
            continue

        _flush_list()
        blocks.append(
            f'<p style="margin:0 0 12px 0;color:#334155;font-size:15px;line-height:1.7;'
            f'text-align:{align};">{_format_inline_markdown(line)}</p>'
        )

    _flush_list()
    return "\n".join(blocks)


def render_executive_email_html(
    subject: str,
    body: str,
    *,
    sender_name: str = "עידן כזם",
    brand_name: str = "DevWorkspace Ops Crew",
) -> str:
    """Wrap email content in a modern Executive Light RTL HTML card with Indigo-Blue header."""
    is_rtl = bool(_HEBREW_RE.search(f"{subject} {body}"))
    direction = "rtl" if is_rtl else "ltr"
    align = "right" if is_rtl else "left"
    safe_subject = html.escape(subject or brand_name)
    safe_sender = html.escape(sender_name)
    safe_brand = html.escape(brand_name)
    content_html = markdown_to_email_html(body, is_rtl=is_rtl)

    return f"""<!DOCTYPE html>
<html lang="{'he' if is_rtl else 'en'}" dir="{direction}">
<head><meta charset="utf-8" /><meta name="viewport" content="width=device-width,initial-scale=1.0" /></head>
<body style="margin:0;padding:24px 12px;background-color:#f4f6fb;font-family:'Segoe UI',Arial,Helvetica,sans-serif;direction:{direction};">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:#f4f6fb;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="max-width:640px;background-color:#ffffff;border-radius:14px;overflow:hidden;border:1px solid #e2e8f0;box-shadow:0 4px 18px rgba(15,23,42,0.06);">
          <tr>
            <td style="background:#2563eb;background-image:linear-gradient(135deg,#1e3a8a 0%,#4f46e5 100%);padding:24px 28px;text-align:{align};direction:{direction};">
              <div style="font-size:11px;letter-spacing:1.2px;text-transform:uppercase;color:#c7d2fe;font-weight:700;margin-bottom:6px;">{safe_brand}</div>
              <div style="font-size:21px;line-height:1.35;color:#ffffff;font-weight:700;">{safe_subject}</div>
            </td>
          </tr>
          <tr>
            <td style="padding:26px 28px 18px 28px;text-align:{align};direction:{direction};">
              {content_html}
            </td>
          </tr>
          <tr>
            <td style="padding:16px 28px 22px 28px;background-color:#f8fafc;border-top:1px solid #e2e8f0;text-align:{align};direction:{direction};">
              <div style="font-size:15px;font-weight:700;color:#0f172a;margin-bottom:2px;">{safe_sender}</div>
              <div style="font-size:13px;color:#4f46e5;font-weight:600;">{safe_brand}</div>
              <div style="font-size:11px;color:#94a3b8;margin-top:8px;">נשלח באופן אוטומטי ומאובטח באמצעות {safe_brand}</div>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


def build_styled_email_message(to_addr: str, subject: str, body: str) -> EmailMessage:
    """Create a multipart/alternative EmailMessage with plain-text fallback + Executive Light HTML."""
    plain_clean = _BOLD_RE.sub(r"\1", body)
    msg = EmailMessage()
    if to_addr and to_addr.strip():
        msg["To"] = to_addr.strip()
    msg["Subject"] = subject
    msg.set_content(f"{plain_clean}\n\n--\nעידן כזם | DevWorkspace Ops Crew")
    msg.add_alternative(render_executive_email_html(subject=subject, body=body), subtype="html")
    return msg
