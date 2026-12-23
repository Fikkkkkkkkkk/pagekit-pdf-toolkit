const table = Uint32Array.from({ length: 256 }, (_, value) => {
  for (let bit = 0; bit < 8; bit++) value = value & 1 ? 0xedb88320 ^ value >>> 1 : value >>> 1
  return value
})

/** A ZIP with the files as they are: PDF and Office files are compressed already. */
export async function zip(files: { name: string; blob: Blob }[]): Promise<Blob> {
  const parts: BlobPart[] = [], list: BlobPart[] = []
  let at = 0, listed = 0
  for (const { name, blob } of files) {
    const data = new Uint8Array(await blob.arrayBuffer()), title = new TextEncoder().encode(name)
    let sum = 0xffffffff
    for (const byte of data) sum = table[(sum ^ byte) & 255] ^ sum >>> 8
    const about = new DataView(new ArrayBuffer(26))  // Needs version 2.0, name in UTF-8, stored, dated 1 January 1980.
    about.setUint16(0, 20, true); about.setUint16(2, 0x0800, true); about.setUint16(8, 0x21, true)
    about.setUint32(10, ~sum >>> 0, true); about.setUint32(14, data.length, true); about.setUint32(18, data.length, true); about.setUint16(22, title.length, true)
    parts.push(new Uint8Array([0x50, 0x4b, 3, 4]), about.buffer, title, data)
    const place = new DataView(new ArrayBuffer(14))
    place.setUint32(10, at, true)
    list.push(new Uint8Array([0x50, 0x4b, 1, 2, 20, 0]), about.buffer, place.buffer, title)
    at += 30 + title.length + data.length
    listed += 46 + title.length
  }
  const end = new DataView(new ArrayBuffer(22))
  end.setUint32(0, 0x06054b50, true); end.setUint16(8, files.length, true); end.setUint16(10, files.length, true); end.setUint32(12, listed, true); end.setUint32(16, at, true)
  return new Blob([...parts, ...list, end.buffer], { type: 'application/zip' })
}
