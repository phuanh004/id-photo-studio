// landmarks: Apple Vision face landmarks for the largest face in one image.
// Usage: landmarks <input-image>   -> JSON on stdout, pixel coordinates, origin top-left.
// Keys: faceBox, leftEye, rightEye, leftEyebrow, rightEyebrow, outerLips, innerLips, nose,
//       faceContour, leftPupil, rightPupil. Exit 2 when no face is found.
import CoreImage
import Foundation
import Vision

let args = CommandLine.arguments
guard args.count == 2, let image = CIImage(contentsOf: URL(fileURLWithPath: args[1])) else {
    FileHandle.standardError.write("usage: landmarks <input-image>\n".data(using: .utf8)!)
    exit(1)
}
let width = image.extent.width, height = image.extent.height
let request = VNDetectFaceLandmarksRequest()
request.revision = VNDetectFaceLandmarksRequestRevision3
try! VNImageRequestHandler(ciImage: image).perform([request])
guard let face = request.results?.max(by: {
    $0.boundingBox.width * $0.boundingBox.height < $1.boundingBox.width * $1.boundingBox.height
}), let lm = face.landmarks else {
    print("{}")
    exit(2)
}
let size = CGSize(width: width, height: height)
func points(_ region: VNFaceLandmarkRegion2D?) -> [[Double]] {
    guard let region = region else { return [] }
    return region.pointsInImage(imageSize: size).map { [Double($0.x), Double(height - $0.y)] }
}
let bb = face.boundingBox
let box: [[Double]] = [[Double(bb.minX * width), Double((1 - bb.maxY) * height)],
                       [Double(bb.maxX * width), Double((1 - bb.minY) * height)]]
let out: [String: [[Double]]] = [
    "faceBox": box,
    "leftEye": points(lm.leftEye), "rightEye": points(lm.rightEye),
    "leftEyebrow": points(lm.leftEyebrow), "rightEyebrow": points(lm.rightEyebrow),
    "outerLips": points(lm.outerLips), "innerLips": points(lm.innerLips),
    "nose": points(lm.nose), "faceContour": points(lm.faceContour),
    "leftPupil": points(lm.leftPupil), "rightPupil": points(lm.rightPupil),
]
print(String(data: try! JSONSerialization.data(withJSONObject: out), encoding: .utf8)!)
