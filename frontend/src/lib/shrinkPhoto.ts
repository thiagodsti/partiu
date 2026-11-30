/**
 * A phone photo is 3–12 MB; the server keeps a 256px square. Shrinking it in
 * the browser first (longest side 1024px, JPEG) saves the upload on a mobile
 * connection. Browsers apply the camera's rotation when decoding, so the
 * result is upright. Anything that fails — an old browser, a format the
 * canvas cannot read — sends the original, which the server handles too.
 */
export const SHRINK_TO = 1024;

export async function shrinkPhoto(file: File): Promise<Blob> {
  try {
    if (typeof createImageBitmap !== 'function') return file;
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, SHRINK_TO / Math.max(bitmap.width, bitmap.height));
    const width = Math.max(1, Math.round(bitmap.width * scale));
    const height = Math.max(1, Math.round(bitmap.height * scale));
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    if (!ctx) return file;
    ctx.drawImage(bitmap, 0, 0, width, height);
    bitmap.close?.();
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.88));
    return blob && blob.size > 0 && blob.size < file.size ? blob : file;
  } catch {
    return file;
  }
}
