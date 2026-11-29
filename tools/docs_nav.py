"""Site navigation for docs/*.html, and a link check.

    python3 tools/docs_nav.py            (any Python 3, stdlib only: the host, or `docker compose run --rm eda ...`)
    python3 tools/docs_nav.py --check    (only check links; exit 1 on a broken one)

PAGES is the site map. Every page gets the same three blocks, rewritten in place between markers so the script can
run again at any time:

- `<!-- site-nav:head -->`: the CSS for the bar, the footer and the lightbox (before </head>);
- `<!-- site-nav -->`: a sticky bar right after <body>, with the page's own entry marked current;
- `<!-- site-nav:foot -->`: a footer with every page and the plans, and a small lightbox script: a click on an
  image that links to an image opens it in place (ctrl/cmd-click still opens a new tab).

Then it checks every relative href and src in docs/: the file must exist and a #fragment must be an id in it.
Add a page: write docs/<page>.html with its own <head>/<body>, add it to PAGES, run this.
"""
import html
import os
import re
import sys
from html.parser import HTMLParser

DOCS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'docs')

PAGES = [   # (file, nav label, one line for the footer and the link title)
    ('index.html', 'Overview', 'What is in this repo, where each piece stands, where to start'),
    ('fpga_die.html', 'FPGA die', 'Die 2: on-chip current-to-frequency lanes, read out by an iCE40 tester'),
    ('status.html', 'Build status', 'Signoff numbers, every chip run, layout renders'),
    ('tester_board.html', 'Tester board', 'One iCE40 board for COB bring-up and FPGA-die characterization'),
    ('matrix_die.html', 'Matrix die', 'Die 1: switch-matrix DUT array, measured with bench SMUs'),
    ('padring_study.html', 'Pad-ring study', 'What if every pad sat on one edge of the FPGA die'),
]
PLANS = [   # repo documents in the footer (relative to docs/)
    ('../README.md', 'README'),
    ('../dies/fpga/PLAN.md', 'FPGA die plan'),
    ('../dies/matrix/PLAN.md', 'Matrix die plan'),
    ('../boards/mezz70-ice40-charz-bringup/PLAN.md', 'Tester board plan'),
    ('../boards/README.md', 'Boards README'),
]

CSS = """<!-- site-nav:head (tools/docs_nav.py) -->
<style>
html{scroll-padding-top:56px}
.site-nav{position:sticky;top:0;z-index:50;background:rgba(12,19,17,.93);backdrop-filter:blur(6px);
  -webkit-backdrop-filter:blur(6px);border-bottom:1px solid var(--shade-2,#105649);padding-top:env(safe-area-inset-top,0px)}
.site-nav-in{max-width:1180px;margin:0 auto;padding:0 20px;display:flex;align-items:center;gap:18px}
.site-brand{font-weight:700;letter-spacing:.3px;color:var(--split-1,#fef0fa);text-decoration:none;white-space:nowrap;
  font-size:14.5px;padding:11px 0}
.site-brand span{color:var(--raw-magenta,#d93aa7)}
.site-links{display:flex;gap:2px;overflow-x:auto;scrollbar-width:none;flex:1}
.site-links::-webkit-scrollbar{display:none}
.site-links a{color:var(--mono-2,#42ae9a);text-decoration:none;font-size:13.5px;white-space:nowrap;
  padding:12px 10px 10px;border-bottom:2px solid transparent}
.site-links a:hover{color:var(--mono-1,#36d9bb)}
.site-links a[aria-current=page]{color:var(--split-1,#fef0fa);border-bottom-color:var(--raw-magenta,#d93aa7)}
.site-foot{border-top:1px solid var(--shade-2,#105649);margin-top:40px;background:var(--shade-4,#0c1311)}
.site-foot-in{max-width:1180px;margin:0 auto;padding:22px 20px 34px;display:grid;
  grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:18px 32px;font-size:13.5px}
.site-foot h4{margin:0 0 8px;font-size:12px;text-transform:uppercase;letter-spacing:.7px;color:var(--mono-2,#42ae9a)}
.site-foot ul{list-style:none;margin:0;padding:0}
.site-foot li{margin:0 0 6px;color:#8c9a96}
.site-foot li a{color:var(--mono-1,#36d9bb);text-decoration:none}
.site-foot li a:hover{text-decoration:underline}
.site-foot li a[aria-current=page]{color:var(--split-1,#fef0fa)}
.site-foot .muted{color:#8c9a96}
dialog.site-lb{border:1px solid var(--shade-2,#105649);border-radius:10px;padding:0;background:#0c1311;
  max-width:96vw;max-height:96vh;color:var(--n-300,#d4d4d4)}
dialog.site-lb::backdrop{background:rgba(0,0,0,.82)}
dialog.site-lb img{display:block;max-width:94vw;max-height:84vh;width:auto;height:auto;margin:0 auto;background:#0c1311}
dialog.site-lb img.paper{background:#fff}
dialog.site-lb .lb-bar{display:flex;gap:14px;align-items:baseline;padding:9px 14px;font-size:13px}
dialog.site-lb .lb-cap{flex:1}
dialog.site-lb a{color:var(--mono-1,#36d9bb)}
dialog.site-lb button{background:none;border:1px solid var(--shade-2,#105649);color:inherit;border-radius:6px;
  padding:2px 10px;cursor:pointer;font:inherit}
</style>
<!-- /site-nav:head -->"""

LIGHTBOX = """<script>
(function(){
  var IMG=/\\.(png|jpe?g|svg|webp|gif)$/i, d=null;
  function open(a){
    if(!d){
      d=document.createElement('dialog');d.className='site-lb';
      d.innerHTML='<img alt=""><div class="lb-bar"><span class="lb-cap"></span>'+
        '<a target="_blank" rel="noopener">full size ↗</a><button type="button">close</button></div>';
      document.body.appendChild(d);
      d.addEventListener('click',function(e){if(e.target===d||e.target.tagName==='BUTTON')d.close();});
    }
    var img=d.querySelector('img'), fig=a.closest('figure'), cap=fig&&fig.querySelector('figcaption');
    var inner=a.querySelector('img');
    img.src=a.getAttribute('href');img.alt=inner?inner.alt:'';
    img.className=/\\.svg$/i.test(a.getAttribute('href'))?'paper':'';
    d.querySelector('.lb-cap').textContent=cap?cap.textContent:(inner?inner.alt:'');
    d.querySelector('.lb-bar a').href=a.getAttribute('href');
    d.showModal();
  }
  document.addEventListener('click',function(e){
    if(e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
    var a=e.target.closest&&e.target.closest('a[href]');
    if(!a||!a.querySelector('img')||!IMG.test(a.getAttribute('href').split('#')[0])||!window.HTMLDialogElement)return;
    e.preventDefault();open(a);
  });
})();
</script>"""


def nav(current):
    links = ''.join(
        f'<a href="{f}" title="{html.escape(desc)}"{" aria-current=page" if f == current else ""}>{label}</a>'
        for f, label, desc in PAGES)
    return ('<!-- site-nav (tools/docs_nav.py) -->\n<nav class="site-nav" aria-label="Site"><div class="site-nav-in">'
            '<a class="site-brand" href="index.html">GF803 <span>Charz</span></a>'
            f'<div class="site-links">{links}</div></div></nav>\n<!-- /site-nav -->')


def foot(current):
    pages = '\n'.join(
        f'<li><a href="{f}"{" aria-current=page" if f == current else ""}>{label}</a> '
        f'<span class="muted">· {html.escape(desc)}</span></li>' for f, label, desc in PAGES)
    plans = '\n'.join(f'<li><a href="{p}">{label}</a> <span class="muted">· <code>{p[3:]}</code></span></li>'
                      for p, label in PLANS)
    return (f'<!-- site-nav:foot (tools/docs_nav.py) -->\n<footer class="site-foot"><div class="site-foot-in">\n'
            f'<div><h4>Pages</h4><ul>\n{pages}\n</ul></div>\n'
            f'<div><h4>Plans and notes in the repo</h4><ul>\n{plans}\n</ul>\n'
            '<p class="muted" style="margin:12px 0 0">Navigation written by <code>tools/docs_nav.py</code>. '
            'Click an image to enlarge it.</p></div>\n'
            f'</div></footer>\n{LIGHTBOX}\n<!-- /site-nav:foot -->')


def put(text, start, end, block, anchor, after):
    """Replace the start..end block, or insert it next to the first `anchor` match."""
    pat = re.compile(re.escape(start) + r'.*?' + re.escape(end), re.S)
    if pat.search(text):
        return pat.sub(lambda m: block, text, count=1)
    m = re.search(anchor, text, re.I)
    if not m:
        raise SystemExit(f'no {anchor!r} to anchor the {start} block')
    i = m.end() if after else m.start()
    return text[:i] + '\n' + block + '\n' + text[i:]


def write_nav():
    for f, _, _ in PAGES:
        path = os.path.join(DOCS, f)
        if not os.path.exists(path):
            raise SystemExit(f'docs/{f} is in PAGES but does not exist')
        text = open(path, encoding='utf-8').read()
        new = put(text, '<!-- site-nav:head', '<!-- /site-nav:head -->', CSS, r'</head>', False)
        new = put(new, '<!-- site-nav (', '<!-- /site-nav -->', nav(f), r'<body[^>]*>', True)
        new = put(new, '<!-- site-nav:foot', '<!-- /site-nav:foot -->', foot(f), r'</body>', False)
        if new != text:
            open(path, 'w', encoding='utf-8', newline='\n').write(new)
            print(f'  docs/{f}: navigation written')
        else:
            print(f'  docs/{f}: up to date')
    extra = sorted(set(x for x in os.listdir(DOCS) if x.endswith('.html')) - {f for f, _, _ in PAGES})
    if extra:
        print('  not in PAGES (no navigation):', ', '.join(extra))


class Refs(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids, self.refs = set(), []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get('id'):
            self.ids.add(a['id'])
        if tag == 'a' and a.get('name'):
            self.ids.add(a['name'])
        for k in ('href', 'src'):
            if a.get(k):
                self.refs.append((self.getpos()[0], a[k]))


def parse(path):
    p = Refs()
    p.feed(open(path, encoding='utf-8').read())
    return p


def check():
    bad, n = [], 0
    cache = {}
    for f in sorted(x for x in os.listdir(DOCS) if x.endswith('.html')):
        page = cache.setdefault(f, parse(os.path.join(DOCS, f)))
        for line, ref in page.refs:
            if re.match(r'^[a-z][a-z0-9+.-]*:', ref, re.I) or ref.startswith('//'):
                continue                                  # http(s):, mailto:, data:
            n += 1
            target, _, frag = ref.partition('#')
            path = os.path.normpath(os.path.join(DOCS, target)) if target else os.path.join(DOCS, f)
            if not os.path.exists(path):
                bad.append(f'docs/{f}:{line}: {ref} (no such file)')
                continue
            if frag and path.endswith('.html'):
                key = os.path.relpath(path, DOCS)
                tgt = cache.setdefault(key, parse(path))
                if frag not in tgt.ids:
                    bad.append(f'docs/{f}:{line}: {ref} (no id "{frag}")')
    print(f'links: {n} relative references checked, {len(bad)} broken')
    for b in bad:
        print('  ' + b)
    return not bad


def main(argv):
    if '--check' not in argv:
        write_nav()
    sys.exit(0 if check() else 1)


if __name__ == '__main__':
    main(sys.argv[1:])
