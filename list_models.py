import os
from dotenv import load_dotenv
from google import genai
load_dotenv('../.env')
client = genai.Client()
for m in client.models.list():
    if 'gemini' in m.name:
        print(m.name)
