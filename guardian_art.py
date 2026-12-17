"""Scalable vector artwork for the Guardian dashboard, with no external assets."""

from base64 import b64encode
from functools import lru_cache
from math import sin


# Each icon occupies a 48-unit square and inherits a two-stop fill.
ICONS = {
    "signal": '<path d="M2 24h3m4-5v10m6-16v22m8-30v38m8-30v22m6-16v10m5-5h4" fill="none" stroke="url(#g)" stroke-width="3.7" stroke-linecap="round"/>',
    "wallet": '<path d="M4 15q0-5 6-5L32 6q5-1 5 5v2H11q-3 0-3 2h31q5 0 5 5v3H33a7 7 0 0 0 0 14h11v2q0 4-5 4H10q-6 0-6-6Z"/><rect x="29" y="26" width="17" height="8" rx="3"/><circle cx="34" cy="30" r="1.7" fill="#001638"/>',
    "coins": '<ellipse cx="24" cy="12" rx="20" ry="8.7"/><ellipse cx="24" cy="12" rx="4" ry="1.9" fill="#104aaa"/><path d="M4 18q19 13 40 0v6q-20 15-40 0Zm0 12q19 13 40 0v6q-20 15-40 0Z"/>',
    "pig": '<path d="M7 20q2-6 8-9l-2-7q7 0 11 5 9-1 14 5l4-5 2 3-4 5q6 10-1 17v8q0 3-6 2l-2-6q-7 2-13 0l-2 6q-6 1-6-2v-8l-4-4H2V20Z"/><path d="M19 15q7-3 13 0" fill="none" stroke="#086f55" stroke-width="2.7" stroke-linecap="round"/><circle cx="12" cy="22" r="1.9" fill="#00535c"/>',
    "shield": '<path d="M24 2Q16 7 5 9v13q0 14 19 24 19-10 19-24V9Q32 7 24 2"/><path d="M21 15a3 3 0 1 1 6 0l-1.6 11h-2.8Z" fill="#290868"/><circle cx="24" cy="32" r="2.5" fill="#290868"/>',
    "clock": '<g fill="none" stroke="url(#g)" stroke-width="4" stroke-linecap="round"><circle cx="22" cy="23" r="17"/><path d="M22 13v11l7 4m6 7 8 8M22 3v2"/></g>',
    "hourglass": '<rect x="5" y="1" width="38" height="6" rx="2"/><rect x="5" y="41" width="38" height="6" rx="2"/><path d="M10 5q0 12 9 17v4q-9 5-9 17h28q0-12-9-17v-4q9-5 9-17Z" fill="none" stroke="url(#g)" stroke-width="2.6"/><path d="M15 14h18l-9 9Zm0 24q9-13 18 0Z"/>',
    "bars": '<rect x="3" y="25" width="11" height="20" rx="3"/><rect x="18" y="15" width="11" height="30" rx="3"/><rect x="33" y="3" width="11" height="42" rx="3"/>',
    "bot": '<rect x="6" y="12" width="36" height="32" rx="7"/><path d="M22 5h4v9h-4zM0 22h4v12H0zm44 0h4v12h-4z"/><circle cx="24" cy="5" r="4"/><g fill="#041a4d"><circle cx="16" cy="25" r="3.5"/><circle cx="32" cy="25" r="3.5"/><rect x="18" y="34" width="12" height="2.7" rx="1.3"/></g>',
    "bolt": '<path d="M19 2h20L28 19h12L13 47l6-21H6Z"/>',
    "alert": '<g fill="none" stroke="url(#g)" stroke-linecap="round" stroke-width="4"><path d="M21 6q3-5 6 0l18 33q2 4-3 4H6q-5 0-3-4Z"/><path d="M24 17v10m0 7v.5"/></g>',
    "history": '<path d="M8 15a18 18 0 1 1-2 14M8 5v12h11m5-4v12l9 4" stroke="url(#g)" stroke-linecap="round" stroke-linejoin="round" stroke-width="3" fill="none"/>',
    "check": '<path d="M42 23A18 18 0 1 1 31 7M15 22l9 10L45 7" stroke="url(#g)" stroke-linecap="round" stroke-linejoin="round" stroke-width="4" fill="none"/>',
    "calendar": '<g fill="none" stroke="url(#g)" stroke-width="3.5" stroke-linecap="round"><rect x="5" y="9" width="38" height="34" rx="4"/><path d="M5 18h38M15 4v10M33 4v10M14 26h2m7 0h2m7 0h2m-20 9h2m7 0h2m7 0h2"/></g>',
    "play": '<circle cx="24" cy="24" r="19" stroke="url(#g)" stroke-width="3.5" fill="none"/><path d="M19 13v22l16-11Z"/>',
    "spark": '<path d="M0 40C10 40 15 27 23 28S37 37 46 32 61 10 72 12L80 10V48H0Z" opacity=".14"/><path d="M0 40C10 40 15 27 23 28S37 37 46 32 61 10 72 12L80 10" fill="none" stroke="url(#g)" stroke-width="2.5"/>',
}


def _image(markup: str, name: str) -> str:
    data = b64encode(markup.encode()).decode()
    return f'<img class="art art-{name}" src="data:image/svg+xml;base64,{data}" alt="" aria-hidden="true">'


@lru_cache(maxsize=None)
def icon(name: str, top: str = "#00ecff", bottom: str = "#0066ff") -> str:
    width = 80 if name == "spark" else 48
    return _image(f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} 48">
      <defs><linearGradient id="g" x2="0" y2="1">
        <stop stop-color="{top}"/><stop offset="1" stop-color="{bottom}"/>
      </linearGradient></defs><g fill="url(#g)">{ICONS[name]}</g></svg>""", name)


def _crest(lock: bool) -> str:
    symbol = (
        '<g fill="none" stroke="#7bfaff" stroke-width="5"><path d="M37 52V40a13 13 0 0 1 26 0v12"/></g>'
        '<rect x="30" y="46" width="40" height="30" rx="5" fill="url(#cyan)"/>'
        '<path d="M48 61a5 5 0 1 1 4 0v8h-4Z" fill="#002667"/>'
        if lock else
        '<path d="M73 34A26 26 0 1 0 75 56H52" stroke="url(#cyan)" stroke-width="10" fill="none"/>'
    )
    return f"""<defs>
      <linearGradient id="edge" x2=".8" y2=".8"><stop stop-color="#00fbff"/><stop offset=".55" stop-color="#0087ff"/><stop offset="1" stop-color="#263bff"/></linearGradient>
      <linearGradient id="cyan" x2="0" y2="1"><stop stop-color="#75ffff"/><stop offset=".45" stop-color="#02d8ff"/><stop offset="1" stop-color="#1262ff"/></linearGradient>
      <linearGradient id="face" x2=".75" y2="1"><stop stop-color="#008cf7"/><stop offset=".45" stop-color="#003990"/><stop offset="1" stop-color="#00083c"/></linearGradient>
      </defs>
      <path d="M50 6Q30 18 8 21v28q0 35 42 56 42-21 42-56V21Q70 18 50 6Z" fill="url(#face)" stroke="url(#edge)" stroke-width="7" stroke-linejoin="round"/>
      <path d="M50 10v91Q12 81 12 49V24Q30 22 50 10Z" fill="#00cbff" opacity=".26"/>
      <path d="M50 10Q67 21 88 24v25q0 32-38 52" opacity=".34" fill="#071340"/>
      {symbol}"""


@lru_cache(maxsize=1)
def logo() -> str:
    return _image(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 112">{_crest(False)}</svg>', "crest")


@lru_cache(maxsize=1)
def shield_wave() -> str:
    """Layer dotted sine curves and a luminous ridge behind the lock."""
    lines = []
    for i in range(-30, 31):
        points = []
        for x in range(-8, 341, 7):
            y = 132 + sin(x / 72 - 1 + i * .062) * 29 + i * 1.18 + sin(x / 43 + i * .09) * 5
            points.append(f"{x},{y:.1f}")
        opacity = .55 if i == 0 else .40 * (1 - abs(i)/33)
        stroke = 'stroke-width="3" filter="url(#glow)"' if i == 0 else 'stroke-dasharray="0.4 4"'
        lines.append(f'<polyline points="{" ".join(points)}" opacity="{opacity:.2f}" {stroke}/>')
    return _image(f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 328 204">
        <defs>
          <filter id="glow" x="-60%" y="-80%" width="220%" height="260%">
            <feGaussianBlur stdDeviation="5" result="b"/>
            <feMerge><feMergeNode in="b"/><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
          </filter>
          <radialGradient id="aura"><stop stop-color="#006aff" stop-opacity=".56"/>
            <stop offset="1" stop-color="#0047ff" stop-opacity="0"/></radialGradient>
        </defs>
        <ellipse cx="164" cy="102" rx="138" ry="100" fill="url(#aura)"/>
        <g stroke="#008aff" stroke-width="1.45" stroke-linecap="round" fill="none">
            {''.join(lines)}
            <path d="M-8 102C68 121 126 187 228 161S309 137 338 139" stroke-width="2.6" stroke="#00befd" filter="url(#glow)"/>
            <path d="M-8 102C68 121 126 187 228 161S309 137 338 139" stroke-width="1" stroke="#86fdff"/>
        </g>
        <g transform="translate(117 32) scale(.94)" filter="url(#glow)">{_crest(True)}</g>
    </svg>""", "wave")
