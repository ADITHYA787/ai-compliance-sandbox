from qdrant_client import QdrantClient
from dotenv import load_dotenv
import os
from sentence_transformers import SentenceTransformer

class HTSService:

    def __init__(self):
        load_dotenv()
        self.qdrant = QdrantClient(url=os.getenv("QDRANT_URL"))
        self.model = SentenceTransformer("intfloat/e5-base-v2")

    
    def search_hts_code(self, product_description: str) -> dict:
        collection_name = os.getenv("COLLECTION_NAME")
        query_vec = self.model.encode([f"query: {product_description}"], normalize_embeddings=True)[0]
        search_result = self.qdrant.query_points(
            collection_name=collection_name,
            query=query_vec,
            limit=3,
            with_payload=True
        )

        return [search_result.points[i].payload for i in range(len(search_result.points))] if search_result.points else []
