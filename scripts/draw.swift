// usage: swift draw.swift <spec.json>   Draws boxes and lines of text into PNG files and one GIF. Uses only macOS's
// CoreGraphics, CoreText and ImageIO, in memory: no window, no screen capture, no other app. Called by render_demo.py.
import CoreGraphics
import CoreText
import Foundation
import ImageIO
import UniformTypeIdentifiers

typealias Dict = [String: Any]
let spec = try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))) as! Dict
let space = CGColorSpace(name: CGColorSpace.sRGB)!

func number(_ v: Any?) -> CGFloat { CGFloat((v as! NSNumber).doubleValue) }

func colour(_ hex: Any?) -> CGColor {
    let v = Int((hex as! String).dropFirst(), radix: 16)!
    return CGColor(colorSpace: space, components: [16, 8, 0].map { CGFloat((v >> $0) & 255) / 255 } + [1])!
}

func picture(_ p: Dict) -> CGImage {
    let (w, h, scale) = (number(p["w"]), number(p["h"]), number(p["scale"]))
    let c = CGContext(data: nil, width: Int(w * scale), height: Int(h * scale), bitsPerComponent: 8, bytesPerRow: 0,
                      space: space, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
    c.scaleBy(x: scale, y: scale)
    for d in p["draw"] as! [Dict] {
        if let b = d["box"] as? [NSNumber] {
            let v = b.map { CGFloat($0.doubleValue) }, r = number(d["radius"])
            c.setFillColor(colour(d["colour"]))
            c.addPath(CGPath(roundedRect: CGRect(x: v[0], y: h - v[1] - v[3], width: v[2], height: v[3]),
                             cornerWidth: r, cornerHeight: r, transform: nil))
            c.fillPath()
            continue
        }
        let line = NSMutableAttributedString()
        for r in d["runs"] as! [Dict] {
            let name = (d["font"] as! String) + (r["bold"] as! Bool ? " Bold" : "")
            line.append(NSAttributedString(string: r["text"] as! String, attributes: [
                NSAttributedString.Key(kCTFontAttributeName as String): CTFontCreateWithName(name as CFString,
                                                                                         number(d["size"]), nil),
                NSAttributedString.Key(kCTForegroundColorAttributeName as String): colour(r["colour"])]))
        }
        let at = d["at"] as! [NSNumber]
        c.textPosition = CGPoint(x: at[0].doubleValue, y: Double(h) - at[1].doubleValue)
        CTLineDraw(CTLineCreateWithAttributedString(line), c)
    }
    return c.makeImage()!
}

func file(_ path: Any?, _ type: UTType, _ count: Int) -> CGImageDestination {
    CGImageDestinationCreateWithURL(URL(fileURLWithPath: path as! String) as CFURL, type.identifier as CFString, count, nil)!
}

for p in spec["stills"] as! [Dict] {
    let png = file(p["out"], .png, 1)
    CGImageDestinationAddImage(png, picture(p), nil)
    if !CGImageDestinationFinalize(png) { exit(1) }
}
let frames = spec["frames"] as! [Dict]
let gif = file(spec["gif"], .gif, frames.count)
CGImageDestinationSetProperties(gif, [kCGImagePropertyGIFDictionary: [kCGImagePropertyGIFLoopCount: 0]] as CFDictionary)
for f in frames {
    CGImageDestinationAddImage(gif, picture(f), [kCGImagePropertyGIFDictionary: [
        kCGImagePropertyGIFDelayTime: number(f["seconds"])]] as CFDictionary)
}
if !CGImageDestinationFinalize(gif) { exit(1) }
