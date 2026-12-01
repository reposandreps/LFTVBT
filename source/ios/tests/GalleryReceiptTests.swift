import Foundation

// No Photos service calls; validate fail-closed local receipt transitions.
@main struct GalleryReceiptTests {
    static func main() throws {
        let url = URL(fileURLWithPath:CommandLine.arguments[1]).appendingPathComponent("receipt.json")
        try requireV4(try GalleryReceipt.read(url) == nil,"Missing receipt")
        let pending = GalleryReceipt.pending(hash:"fixture",date:123)
        try writeDurableJSON(pending,to:url)
        try requireV4(try GalleryReceipt.read(url)?.maySubmit == false,"Pending transaction must not be submitted twice")
        let published = pending.committed()
        try writeDurableJSON(published,to:url)
        try requireV4(try GalleryReceipt.read(url)?.maySubmit == false,"Successful save must not duplicate")
        let failed = pending.failed("explicit failure",uncertain:false)
        try writeDurableJSON(failed,to:url)
        try requireV4(try GalleryReceipt.read(url)?.maySubmit == true,"Confirmed failure can retry")
        let ambiguous = pending.failed("receipt failed after submission",uncertain:true)
        try writeDurableJSON(ambiguous,to:url)
        try requireV4(try GalleryReceipt.read(url)?.maySubmit == false,"Ambiguous save must not duplicate")
        try Data("invalid".utf8).write(to:url)
        do { _ = try GalleryReceipt.read(url) } catch {
            print("Add-only Photos local receipt tests PASS")
            return
        }
        throw V4Error.invalid("Corrupt receipt must fail closed")
    }
}
