from io import BytesIO
from pathlib import PurePath
from zipfile import ZipFile
from xml.etree import ElementTree


def pdf_text(content,max_chars):
    from pypdf import PdfReader,apply_configuration
    if b'%PDF-' not in content[:1024]:return None,'PDFとして読み取れませんでした'
    with apply_configuration(maximum_declared_stream_length=5*1024*1024,zlib_maximum_output_length=5*1024*1024,
        lzw_maximum_output_length=5*1024*1024,run_length_maximum_output_length=5*1024*1024,
        array_based_stream_maximum_output_length=5*1024*1024,stream_decoding_work_maximum_length=20*1024*1024,
        stream_parsing_work_maximum_count=200000,page_tree_maximum_page_entries=2000,xform_maximum_invocations_per_extraction=100):
        reader=PdfReader(BytesIO(content),strict=True)
        if reader.is_encrypted:return None,'暗号化されたPDFのため本文を省略'
        chunks=[]
        for page in reader.pages[:10]:
            chunks.append((page.extract_text() or '')[:max_chars])
            if sum(map(len,chunks))>=max_chars:break
        value=chr(10).join(chunks).strip()
        return (value[:max_chars],'一部抜粋') if value else (None,'文字情報がないため本文を取得できません')


def extract_learning_text(filename,content,max_chars=2000):
    suffix=PurePath(filename or '').suffix.lower()
    try:
        if suffix in ('.txt','.md','.csv','.py','.js','.html','.css','.sql','.json'):
            try:value=content.decode('utf-8-sig')
            except UnicodeDecodeError:value=content.decode('cp932')
        elif suffix=='.docx':
            with ZipFile(BytesIO(content)) as archive:
                info=archive.getinfo('word/document.xml')
                if info.file_size>2*1024*1024:return None,'文書が大きいため本文を省略'
                root=ElementTree.fromstring(archive.read(info))
                value=' '.join(node.text or '' for node in root.iter() if node.tag.endswith('}t'))
        elif suffix=='.pdf':return pdf_text(content,max_chars)
        else:return None,'この形式の本文抽出には未対応'
        value=value.strip()
        return (value[:max_chars],'一部抜粋') if value else (None,'文字情報がないため本文を取得できません')
    except Exception:return None,'本文を読み取れませんでした'
