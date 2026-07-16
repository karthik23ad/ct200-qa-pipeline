"""
Diagnostic script — NOT the real parser.
Prints every text span in the PDF along with its font size and whether it
looks bold, so we can see the heading-hierarchy signal before writing any
real parsing logic.

Run: python diagnostic.py data/ct200_manual.pdf
"""
import sys
import fitz  # PyMuPDF


def inspect(pdf_path):
    doc = fitz.open(pdf_path)
    seen_sizes = {}

    for page_num, page in enumerate(doc, start=1):
        blocks = page.get_text("dict")["blocks"]
        for block in blocks:
            if "lines" not in block:
                continue
            for line in block["lines"]:
                for span in line["spans"]:
                    text = span["text"].strip()
                    if not text:
                        continue
                    size = round(span["size"], 1)
                    font = span["font"]
                    is_bold = "Bold" in font
                    seen_sizes.setdefault(size, []).append(text)
                    print(f"p{page_num:>2} | size={size:>5} | bold={is_bold!s:5} | font={font:<25} | text={text[:60]}")

    print("\n--- SUMMARY: distinct font sizes found (largest = likely top-level headings) ---")
    for size in sorted(seen_sizes.keys(), reverse=True):
        examples = seen_sizes[size][:3]
        print(f"size={size:>5}  count={len(seen_sizes[size]):>3}  examples={examples}")


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "data/ct200_manual.pdf"
    inspect(path)
