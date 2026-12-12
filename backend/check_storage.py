from dotenv import load_dotenv
from pymongo import MongoClient
import os

load_dotenv()

client = MongoClient(os.getenv("MONGO_URI"))
db = client[os.getenv("MONGO_DB")]

print("Database:", db.name)

stats = db.command("dbStats")

for key in ["dataSize", "storageSize", "indexSize", "totalSize"]:
    print(f"{key}: {stats.get(key, 0) / 1024**2:.2f} MB")

print("\nCollection analysis:")

for name in db.list_collection_names():
    s = db.command("collStats", name)

    print(f"\nCollection: {name}")
    print("Documents:", s.get("count", 0))
    print("Data size:", round(s.get("size", 0) / 1024**2, 2), "MB")
    print("Storage size:", round(s.get("storageSize", 0) / 1024**2, 2), "MB")
    print("Average document size:", s.get("avgObjSize", 0), "bytes")

client.close()