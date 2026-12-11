import io
from PIL import Image
from pypdf import PdfReader
import pytesseract


def extrair_texto_arquivo(uploaded_file) -> str:
  """Extrai texto bruto de arquivos PDF ou imagens (OCR em Português)."""
  if uploaded_file is None:
    return ""
  if uploaded_file.type == "application/pdf":
    leitor = PdfReader(io.BytesIO(uploaded_file.read()))
    return "\n".join(pagina.extract_text() or "" for pagina in leitor.pages)
  if uploaded_file.type.startswith("image/"):
    imagem = Image.open(io.BytesIO(uploaded_file.read()))
    return pytesseract.image_to_string(imagem, lang="por")
  return ""
