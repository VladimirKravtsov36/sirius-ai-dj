"""Private player for SSH tunneling, independent of the sync process."""
from starlette.applications import Starlette
from starlette.staticfiles import StaticFiles
from starlette.routing import Mount
import uvicorn

if __name__=='__main__':
    app=Starlette(routes=[Mount('/',app=StaticFiles(directory='/workspace/ai-dj/night/web',html=True))])
    uvicorn.run(app,host='127.0.0.1',port=18796)
