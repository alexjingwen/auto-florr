import Foundation
import Vision
for path in CommandLine.arguments.dropFirst() {
 let request = VNRecognizeTextRequest()
 request.recognitionLanguages = ["zh-Hant","zh-Hans","en-US"]
 request.usesLanguageCorrection = false
 request.recognitionLevel = .accurate
 try VNImageRequestHandler(url:URL(fileURLWithPath:path)).perform([request])
 var rows = [[String:Any]]()
 for o in request.results ?? [] {
  if let t=o.topCandidates(1).first {
   let b=o.boundingBox
   rows.append(["text":t.string,"score":t.confidence,"box":[b.minX,1-b.maxY,b.maxX,1-b.minY]])
  }
 }
 print(String(data:try JSONSerialization.data(withJSONObject:rows),encoding:.utf8)!)
}
