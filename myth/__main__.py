import os

import uvicorn

from myth.main import app

if __name__ == "__main__":
    uvicorn.run(
        app,
        host=os.getenv("BIND", "127.0.0.1"),
        port=int(os.getenv("PORT", "8080")),
        access_log=False,
    )
