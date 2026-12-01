// Generate the exact Android vector artwork into an opaque iOS app icon.
import Foundation
import CoreGraphics
import ImageIO

final class Vector: NSObject, XMLParserDelegate {
    var paths: [(String,String)] = []
    var width = 0.0, height = 0.0
    func parser(_ parser: XMLParser, didStartElement name: String, namespaceURI: String?,
                qualifiedName: String?, attributes: [String:String]) {
        if name == "vector" {
            width = Double(attributes["android:viewportWidth"] ?? "") ?? 0
            height = Double(attributes["android:viewportHeight"] ?? "") ?? 0
        } else if name == "path", let color = attributes["android:fillColor"],
                  let data = attributes["android:pathData"] { paths.append((color,data)) }
    }
}
enum IconError: Error { case invalidVector, invalidPath, renderFailed }

func path(_ data: String) throws -> CGPath {
    // The canonical icon uses only absolute M/L/H/V/Q/Z. Refuse other
    // commands instead of silently rendering a different logo.
    let re = try NSRegularExpression(pattern: "[A-Za-z]|[-+]?(?:[0-9]*\\.)?[0-9]+")
    let matches = re.matches(in: data, range: NSRange(data.startIndex...,in:data))
    let tokens = matches.compactMap { Range($0.range,in:data).map { String(data[$0]) } }
    let residue = re.stringByReplacingMatches(in: data, range:NSRange(data.startIndex...,in:data), withTemplate:"")
    guard residue.allSatisfy({ $0.isWhitespace || $0 == "," }) else { throw IconError.invalidPath }
    var i = 0, cursor = CGPoint.zero, origin = CGPoint.zero
    let result = CGMutablePath()
    func number() throws -> CGFloat {
        guard i < tokens.count, let n = Double(tokens[i]), n.isFinite else { throw IconError.invalidPath }
        i += 1; return CGFloat(n)
    }
    func point() throws -> CGPoint { try CGPoint(x:number(),y:number()) }
    while i < tokens.count {
        let command = tokens[i]; i += 1
        switch command {
        case "M": cursor = try point(); origin = cursor; result.move(to:cursor)
        case "L": cursor = try point(); result.addLine(to:cursor)
        case "H": cursor.x = try number(); result.addLine(to:cursor)
        case "V": cursor.y = try number(); result.addLine(to:cursor)
        case "Q": let control = try point(); cursor = try point(); result.addQuadCurve(to:cursor,control:control)
        case "Z": result.closeSubpath(); cursor = origin
        default: throw IconError.invalidPath
        }
    }
    return result
}

guard CommandLine.arguments.count == 3 else {
    fputs("Usage: swift generate-app-icon.swift android-vector.xml AppIcon.png\n",stderr); exit(2)
}
let source = URL(fileURLWithPath:CommandLine.arguments[1]), dest = URL(fileURLWithPath:CommandLine.arguments[2])
let vector = Vector()
let parser = XMLParser(data:try Data(contentsOf:source)); parser.delegate = vector
guard parser.parse(), vector.width == 108, vector.height == 108, !vector.paths.isEmpty else { throw IconError.invalidVector }
let size = 1024
guard let context = CGContext(data:nil,width:size,height:size,bitsPerComponent:8,bytesPerRow:size*4,
    space:CGColorSpace(name:CGColorSpace.sRGB)!,bitmapInfo:CGImageAlphaInfo.noneSkipLast.rawValue) else { throw IconError.renderFailed }
context.setFillColor(red:0,green:28/255,blue:53/255,alpha:1)
context.fill(CGRect(x:0,y:0,width:size,height:size))
context.translateBy(x:0,y:CGFloat(size)); context.scaleBy(x:CGFloat(size)/108,y:-CGFloat(size)/108)
context.setShouldAntialias(true)
for (color,data) in vector.paths {
    guard color.count == 7, color.first == "#", let rgb = UInt32(color.dropFirst(),radix:16) else { throw IconError.invalidVector }
    context.setFillColor(red:CGFloat((rgb>>16)&255)/255,green:CGFloat((rgb>>8)&255)/255,blue:CGFloat(rgb&255)/255,alpha:1)
    context.addPath(try path(data)); context.fillPath(using:.winding)
}
guard let image = context.makeImage(), let output = CGImageDestinationCreateWithURL(dest as CFURL,"public.png" as CFString,1,nil) else { throw IconError.renderFailed }
CGImageDestinationAddImage(output,image,nil)
guard CGImageDestinationFinalize(output) else { throw IconError.renderFailed }
