from google import genai
from dotenv import dotenv_values
from pathlib import Path

config = dotenv_values(
    Path(__file__).resolve().parents[2] / ".env"
)

client = genai.Client(
    api_key=config["GEMINI_API_KEY"]
)

print("Available Gemini models:\n")

for model in client.models.list():
    if "generateContent" in (model.supported_actions or []):
        print(model.name)