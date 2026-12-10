"""Compare peak RSS: in-process parsing vs recycled worker process.
Usage: python -m benchmarks.memory_bench [n_pdfs] [pages]"""
import gc, os, sys, threading, time
import psutil, pymupdf
from src.extractor import extract_tables_from_pdf, extract_tables_isolated, _reset_pool

def make_pdf(pages, rows=int(os.environ.get("ROWS", "60"))):
    doc = pymupdf.open()
    for p in range(pages):
        page = doc.new_page()
        ox, oy, rh, cw = 40, 60, 11, [90, 150, 90, 80, 90]
        for r in range(rows + 1):
            page.draw_line((ox, oy + r*rh), (ox + sum(cw), oy + r*rh), width=.5)
        x = ox
        for w in cw + [0]:
            page.draw_line((x, oy), (x, oy + rows*rh), width=.5); x += w
        for r in range(rows):
            xc = ox
            for c, w in enumerate(cw):
                page.insert_text((xc+3, oy+r*rh+9), f"R{p}-{r}-C{c}", fontsize=7); xc += w
    b = doc.tobytes(); doc.close(); return b

def tree_rss():
    me = psutil.Process(os.getpid())
    return sum(pr.memory_info().rss for pr in [me] + me.children(recursive=True))

def run(label, fn, pdf, n):
    peak = [0]; stop = threading.Event()
    def mon():
        while not stop.is_set():
            peak[0] = max(peak[0], tree_rss()); time.sleep(0.02)
    t = threading.Thread(target=mon); t.start()
    t0 = time.time()
    for _ in range(n):
        fn(pdf, max_pages=25); gc.collect()
    dt = time.time() - t0; time.sleep(0.2)
    final = tree_rss(); stop.set(); t.join()
    print(f"{label:12s} peak={peak[0]/1e6:7.1f} MB  final={final/1e6:7.1f} MB  time={dt:5.1f}s")

if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    pages = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    pdf = make_pdf(pages)
    print(f"{n} PDFs, {pages} pages, {len(pdf)/1e3:.0f} KB each; baseline={tree_rss()/1e6:.1f} MB")
    mode = os.environ.get("MODE", "both")
    if mode in ("both", "inproc"): run("in-process", extract_tables_from_pdf, pdf, n)
    if mode in ("both", "isolated"):
        run("isolated", extract_tables_isolated, pdf, n); _reset_pool()
