// fgmask: Apple Vision foreground (subject) mask for one image.
// Usage: fgmask <input-image> <output-mask.png>
// Output is a single-channel PNG the same size as the input: 255 = subject, 0 = background.
// Exit 2 when Vision finds no subject.
import AppKit
import CoreImage
import Vision

let args = CommandLine.arguments
guard args.count == 3 else {
    FileHandle.standardError.write("usage: fgmask <input-image> <output-mask.png>\n".data(using: .utf8)!)
    exit(1)
}
guard let input = CIImage(contentsOf: URL(fileURLWithPath: args[1])) else {
    FileHandle.standardError.write("cannot read \(args[1])\n".data(using: .utf8)!)
    exit(1)
}
let request = VNGenerateForegroundInstanceMaskRequest()
let handler = VNImageRequestHandler(ciImage: input)
do { try handler.perform([request]) } catch {
    FileHandle.standardError.write("vision failed: \(error)\n".data(using: .utf8)!)
    exit(1)
}
guard let result = request.results?.first else {
    print("NO SUBJECT")
    exit(2)
}
let buffer = try! result.generateScaledMaskForImage(forInstances: result.allInstances, from: handler)
let mask = CIImage(cvPixelBuffer: buffer)
let cg = CIContext().createCGImage(mask, from: mask.extent)!
let png = NSBitmapImageRep(cgImage: cg).representation(using: .png, properties: [:])!
try! png.write(to: URL(fileURLWithPath: args[2]))
print("mask \(cg.width)x\(cg.height)")
