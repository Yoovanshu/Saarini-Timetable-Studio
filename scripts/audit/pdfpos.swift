// Dump every text line of every page of a PDF with its position, using PDFKit.
// usage: pdfpos <file.pdf>   output: tab separated  page  x  y(top-down)  w  h  text
import PDFKit
import Foundation
let url = URL(fileURLWithPath: CommandLine.arguments[1])
guard let doc = PDFDocument(url: url) else { print("cannot open"); exit(1) }
print("PAGES\t\(doc.pageCount)")
for i in 0..<doc.pageCount {
    guard let page = doc.page(at: i) else { continue }
    let box = page.bounds(for: .mediaBox)
    print("PAGE\t\(i+1)\t\(Int(box.width))\t\(Int(box.height))")
    guard let sel = page.selection(for: box) else { continue }
    for line in sel.selectionsByLine() {
        let b = line.bounds(for: page)
        let t = (line.string ?? "").replacingOccurrences(of: "\n", with: " ").replacingOccurrences(of: "\t", with: " ")
        print("L\t\(i+1)\t\(String(format: "%.1f", b.minX))\t\(String(format: "%.1f", box.height - b.maxY))\t\(String(format: "%.1f", b.width))\t\(String(format: "%.1f", b.height))\t\(t)")
    }
}
