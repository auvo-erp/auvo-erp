// Fotos von Belegen vor dem Hochladen verkleinern (seit 0.66).

/** Längste Seite in Pixeln: Ein Kassenbon bleibt damit gut lesbar. */
const MAX_EDGE = 2400;
const QUALITY = 0.85;

export function targetSize(width: number, height: number): { width: number; height: number } {
  const scale = Math.min(1, MAX_EDGE / Math.max(width, height));
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) };
}

/**
 * Bild als JPEG neu speichern: kleiner, richtig herum und ohne Angaben der Kamera (Ort, Gerät).
 * PDF bleibt unverändert. Kann der Browser das Bild nicht lesen (z. B. HEIC), gibt es einen Fehler.
 */
export async function preparePhoto(file: File): Promise<File> {
  if (file.type === "application/pdf" || /\.pdf$/i.test(file.name)) return file;
  let image: ImageBitmap;
  try {
    image = await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    throw new Error("Dieses Bild kann der Browser nicht lesen. Bitte als JPEG, PNG oder PDF wählen.");
  }
  const { width, height } = targetSize(image.width, image.height);
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Das Foto lässt sich in diesem Browser nicht verarbeiten.");
  context.fillStyle = "white"; // durchsichtige PNG
  context.fillRect(0, 0, width, height);
  context.drawImage(image, 0, 0, width, height);
  image.close();
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", QUALITY));
  if (!blob) throw new Error("Das Foto lässt sich in diesem Browser nicht verarbeiten.");
  return new File([blob], `${file.name.replace(/\.[^.]*$/, "") || "beleg"}.jpg`, { type: "image/jpeg" });
}
