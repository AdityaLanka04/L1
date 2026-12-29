"""Image-only scans and photos become searchable text through the configured AI vision model."""
import io

import pytest

from services import document_processor as dp


class FakeVision:
    def __init__(self): self.calls = []

    def generate_with_images(self, prompt, images, max_tokens, temperature):
        self.calls.append((prompt, images))
        assert temperature == 0.0 and all(i['mime_type'].startswith('image/') and i['data'] for i in images)
        start = sum(len(c[1]) for c in self.calls[:-1])
        return '\n'.join(f'=== PAGE {n} ===\nPage {start + n}: Photosynthesis converts light energy into chemical energy stored in glucose molecules.' for n in range(1, len(images) + 1))


def scanned_pdf(pages):
    import fitz
    from PIL import Image
    png = io.BytesIO(); Image.new('RGB', (200, 260), 'white').save(png, 'PNG')
    doc = fitz.open()
    for _ in range(pages):
        page = doc.new_page()
        page.insert_image(page.rect, stream=png.getvalue())  # an image, no text layer
    out = doc.tobytes(); doc.close(); return out


@pytest.fixture
def vision(monkeypatch):
    fake = FakeVision()
    monkeypatch.setattr(dp, '_vision_client', lambda: fake)
    monkeypatch.setattr(dp, '_extract_pages_with_tesseract_ocr', lambda b: None)  # as on a server without Tesseract
    monkeypatch.setattr(dp, 'infer_grade_level', lambda text: '')
    return fake


def test_scanned_pdf_is_transcribed_page_by_page(vision):
    result = dp.process_upload(scanned_pdf(6), 'chapter3-scan.pdf', subject='biology')
    assert not result.get('error'), result.get('error')
    assert len(vision.calls) == 2 and [len(c[1]) for c in vision.calls] == [4, 2]  # batched
    assert 'OCR engine' in vision.calls[0][0] and 'Do not summarise' in vision.calls[0][0]
    assert result['pdf_parser'] == 'ocr-ai' and result['pdf_page_count'] == 6
    text = ' '.join(c if isinstance(c, str) else c['text'] for c in result['chunks'])
    assert 'Page 1:' in text and 'Page 6:' in text
    assert result['has_page_tracking'] and result['chunk_pages']


def test_photo_of_notes_becomes_text(vision):
    from PIL import Image
    jpg = io.BytesIO(); Image.new('RGB', (40, 40), 'white').save(jpg, 'JPEG')
    result = dp.process_upload(jpg.getvalue(), 'board-notes.JPG', subject='biology')
    assert not result.get('error') and result['chunks']
    assert vision.calls[0][1][0]['mime_type'] == 'image/jpeg'


def test_unmarked_single_page_reply_is_kept(monkeypatch):
    class Plain:
        def generate_with_images(self, prompt, images, max_tokens, temperature):
            return 'Newton’s second law: force equals mass times acceleration, measured in newtons.'
    monkeypatch.setattr(dp, '_vision_client', lambda: Plain())
    assert dp.ai_transcribe_images([{'data': b'x', 'mime_type': 'image/png'}]) == ['Newton’s second law: force equals mass times acceleration, measured in newtons.']


def test_clear_errors_without_vision_or_text(monkeypatch):
    monkeypatch.setattr(dp, '_vision_client', lambda: None)
    monkeypatch.setattr(dp, '_extract_pages_with_tesseract_ocr', lambda b: None)
    result = dp.process_upload(b'\x89PNG fake', 'photo.png')
    assert 'AI vision provider' in result['error'] and not result['chunks']
    assert dp.process_upload(b'x' * (dp.MAX_IMAGE_BYTES + 1), 'huge.png')['error'].startswith('Images must be 15 MB')

    class Blank:
        def generate_with_images(self, *a): return '=== PAGE 1 ===\n'
    monkeypatch.setattr(dp, '_vision_client', lambda: Blank())
    assert dp.process_upload(b'\x89PNG', 'blank.png')['error'] == 'No readable text was found in this image.'


def test_a_failing_vision_call_does_not_crash_the_upload(monkeypatch):
    class Down:
        def generate_with_images(self, *a): raise RuntimeError('quota exhausted')
    monkeypatch.setattr(dp, '_vision_client', lambda: Down())
    monkeypatch.setattr(dp, '_extract_pages_with_tesseract_ocr', lambda b: None)
    result = dp.process_upload(scanned_pdf(1), 'scan.pdf', subject='biology')
    assert result['error'] and not result['chunks']


def test_ai_ocr_can_be_switched_off(monkeypatch):
    monkeypatch.setenv('AI_OCR_ENABLED', 'false')
    assert dp._vision_client() is None
