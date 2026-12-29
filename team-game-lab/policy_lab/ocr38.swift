// 通过长度前缀读取内存中的 PNG，逐帧返回整词识别结果，不落盘。
import Foundation
import Vision
struct Word: Codable {
    let text: String
    let conf: Float
    let x,y,w,h: Double
}

func readData(_ size: Int) -> Data? {
    var data=Data()
    while data.count<size {
        let part=FileHandle.standardInput.readData(ofLength:size-data.count)
        if part.isEmpty { return nil }
        data.append(part)
    }
    return data
}

func words(_ png: Data) throws -> [Word] {
    let req=VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.recognitionLanguages = ["zh-Hans","en-US"]
    req.usesLanguageCorrection = true
    try VNImageRequestHandler(data: png, options: [:]).perform([req])
    return (req.results ?? []).compactMap { observation in
        guard let c=observation.topCandidates(1).first else { return nil }
        let b=observation.boundingBox
        return Word(text:c.string,conf:c.confidence,x:b.minX,y:1-b.maxY,w:b.width,h:b.height)
    }
}

while let header=readData(4) {
    let size=header.reduce(0){($0 << 8) | Int($1)}
    guard size>0, size<=16777216, let png=readData(size) else { break }
    autoreleasepool {
        let data=(try? JSONEncoder().encode(words(png))) ?? Data("null".utf8)
        FileHandle.standardOutput.write(data + Data([10]))
    }
}
