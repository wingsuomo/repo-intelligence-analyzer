"""Small Document/TextSplitter contract for the upstream line-tracking class.

Adaptation: bound chunks by source lines and characters, preserving exact
substrings, instead of AdalFlow's tokenizer. No embedding model is used here.
"""
from dataclasses import dataclass,field


@dataclass
class Document:
    id: str
    text: str
    meta_data: dict = field(default_factory=dict)
    parent_doc_id: str = ''
    order: int = 0


class TextSplitter:
    def call(self,documents):
        result=[]
        for doc in documents:
            lines=doc.text.splitlines(keepends=True)
            start,order=0,0
            while start<len(lines):
                end=start+1
                while end<len(lines) and end-start<32 and sum(len(x) for x in lines[start:end+1])<=1600:
                    end+=1
                text=''.join(lines[start:end]).rstrip('\n')
                # Single generated/minified lines remain searchable in bounded
                # windows. Citations still refer to their exact source line.
                for offset in range(0,max(1,len(text)),1600):
                    part=text[offset:offset+1800]
                    if part.strip():
                        result.append(Document(f'{doc.id}:{order}',part,doc.meta_data,doc.id,order));order+=1
                start=max(start+1,end-4) if end<len(lines) else end
        return result
