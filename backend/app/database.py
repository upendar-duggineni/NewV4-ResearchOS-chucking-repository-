from pymongo import MongoClient
from .config import MONGO_URI, MONGO_DB
db = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)[MONGO_DB]
publications = db.publications
pages = db.pages
