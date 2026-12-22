// Helper for cut.py: finds faces and upper bodies in pictures, with the detection built into macOS.
// Run: swift people.swift <folder with .jpg files>
// Prints one line per picture. Each person part is kind,x,y,width: F (face) or B (body), middle and width as a share of
// the picture, x from the left, y from the top.
import Foundation
import Vision

let folder = URL(fileURLWithPath: CommandLine.arguments[1])
let files = try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
    .filter { $0.pathExtension == "jpg" }.sorted { $0.lastPathComponent < $1.lastPathComponent }
func text(_ kind: String, _ box: CGRect) -> String {
    String(format: "%@,%.4f,%.4f,%.4f", kind, box.midX, 1 - box.midY, box.width)
}
for file in files {
    let faces = VNDetectFaceRectanglesRequest(), bodies = VNDetectHumanRectanglesRequest()
    bodies.upperBodyOnly = true
    try VNImageRequestHandler(url: file).perform([faces, bodies])
    let parts = (faces.results ?? []).map { text("F", $0.boundingBox) } + (bodies.results ?? []).map { text("B", $0.boundingBox) }
    print(([file.lastPathComponent] + parts).joined(separator: " "))
}
