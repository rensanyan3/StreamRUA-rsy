import base64,io,threading,zlib
from fastapi import FastAPI
from PIL import Image
import torch
from transformers import Sam3Model,Sam3Processor
from pathlib import Path
root=str(Path(__file__).parent/'sam3')
app=FastAPI()
lock=threading.Lock()
processor=Sam3Processor.from_pretrained(root,local_files_only=True)
model=Sam3Model.from_pretrained(root,local_files_only=True).eval().to('cuda')
@app.get('/health')
def health(): return {'ready':True,'score_prefilter':0.0}
@app.post('/segment')
def segment(data:dict):
    im=Image.open(io.BytesIO(base64.b64decode(data['image_base64']))).convert('RGB')
    with lock,torch.inference_mode():
        inputs=processor(images=im,text=data['text_prompt'],return_tensors='pt').to('cuda')
        pred=model(**inputs)
        out=processor.post_process_instance_segmentation(pred,threshold=0.0,mask_threshold=0.5,target_sizes=[(im.height,im.width)])[0]
        return {'results':[dict(shape=[im.height,im.width],score=float(s),mask_base64=base64.b64encode(zlib.compress(m.byte().cpu().numpy().tobytes())).decode()) for m,s in zip(out['masks'],out['scores'])]}
if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=8114)
