# -*- coding: utf-8 -*-
"""
Tools v5.0 - Intelligence Autonoma
==================================
Funzioni complete per permettere a RLM di esplorare autonomamente il database.

L'AI può:
- Vedere tutti i tag disponibili
- Contare documenti per tag
- Elencare file per tag
- Cercare semanticamente
- Ottenere contenuto completo di un file
- Esplorare liberamente la knowledge base

IMPORTANTE: Queste funzioni sono progettate per essere chiamate
direttamente da RLM nel suo ambiente REPL.
"""
from qdrant_client import QdrantClient, models
from sentence_transformers import SentenceTransformer
from typing import Optional, List, Dict, Any
from collections import defaultdict

# ============================================
# CONFIGURAZIONE
# ============================================
try:
    from config import QDRANT_URL, QDRANT_HOST, QDRANT_PORT, COLLECTION_NAME
    print(f"Tools v5: Config caricato (Qdrant: {QDRANT_URL})")
except ImportError:
    QDRANT_HOST = "192.168.1.6"
    QDRANT_PORT = 6333
    QDRANT_URL = f"http://{QDRANT_HOST}:{QDRANT_PORT}"
    COLLECTION_NAME = "agenzia_memory"
    print(f"Tools v5: Config default (Qdrant: {QDRANT_URL})")

# ============================================
# INIZIALIZZAZIONE
# ============================================
print(f"Tools v5: Connessione a {QDRANT_URL}...")

try:
    qdrant = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT, timeout=30)
    qdrant.get_collections()
    print("Tools v5: ✅ Connesso!")
except Exception as e:
    print(f"Tools v5: ❌ ERRORE connessione Qdrant: {e}")
    qdrant = None

# Encoder per embeddings
encoder = SentenceTransformer("all-MiniLM-L6-v2")


# ============================================
# FUNZIONI DI ESPLORAZIONE (per RLM autonomo)
# ============================================

def list_all_tags() -> Dict[str, int]:
    """
    Restituisce TUTTI i tag nel database con il conteggio dei chunks.
    
    Uso tipico da RLM:
        tags = list_all_tags()
        # {'CHAT_NIKE': 45, 'RESEARCH_ADS': 120, 'CLIENTE_ALPHA': 30, ...}
    
    Returns:
        Dict con tag -> numero di chunks
    """
    if qdrant is None:
        return {"error": "Connessione Qdrant non disponibile"}
    
    try:
        tags_count = defaultdict(int)
        offset = None
        
        while True:
            results, offset = qdrant.scroll(
                collection_name=COLLECTION_NAME,
                limit=100,
                offset=offset,
                with_payload=["client_name"]
            )
            
            for point in results:
                if point.payload and "client_name" in point.payload:
                    tag = point.payload["client_name"]
                    tags_count[tag] += 1
            
            if offset is None:
                break
        
        return dict(sorted(tags_count.items()))
    
    except Exception as e:
        return {"error": str(e)}


def list_files_by_tag(tag: str) -> List[Dict[str, Any]]:
    """
    Elenca TUTTI i file unici associati a un tag specifico.
    
    Uso tipico da RLM:
        files = list_files_by_tag("CHAT_AICLUSTER_PROJECT")
        # [{'filename': 'doc1.md', 'chunks': 5, 'doc_type': 'Chat'}, ...]
    
    Args:
        tag: Il tag da cercare (es. "CHAT_NIKE", "RESEARCH_ADS")
    
    Returns:
        Lista di dict con info su ogni file
    """
    if qdrant is None:
        return [{"error": "Connessione Qdrant non disponibile"}]
    
    try:
        tag = tag.upper().strip()
        
        qdrant_filter = models.Filter(
            must=[
                models.FieldCondition(
                    key="client_name",
                    match=models.MatchValue(value=tag)
                )
            ]
        )
        
        files_info = defaultdict(lambda: {"chunks": 0, "doc_type": "", "date": ""})
        offset = None
        
        while True:
            results, offset = qdrant.scroll(
                collection_name=COLLECTION_NAME,
                scroll_filter=qdrant_filter,
                limit=100,
                offset=offset,
                with_payload=["filename", "doc_type", "date"]
            )
            
            for point in results:
                if point.payload:
                    filename = point.payload.get("filename", "Unknown")
                    files_info[filename]["chunks"] += 1
                    files_info[filename]["doc_type"] = point.payload.get("doc_type", "")
                    files_info[filename]["date"] = point.payload.get("date", "")[:10]  # Solo data
            
            if offset is None:
                break
        
        # Converti in lista
        result = []
        for filename, info in sorted(files_info.items()):
            result.append({
                "filename": filename,
                "chunks": info["chunks"],
                "doc_type": info["doc_type"],
                "date": info["date"]
            })
        
        return result if result else [{"message": f"Nessun file trovato con tag '{tag}'"}]
    
    except Exception as e:
        return [{"error": str(e)}]


def get_file_content(filename: str, max_chunks: int = 50) -> str:
    """
    Recupera il CONTENUTO COMPLETO di un file specifico.
    
    Uso tipico da RLM:
        content = get_file_content("Claude-Richiesta di chiarimenti.md")
        # Restituisce tutto il testo del file, ricomposto dai chunks
    
    Args:
        filename: Nome esatto del file
        max_chunks: Massimo numero di chunks da recuperare (default 50)
    
    Returns:
        Testo completo del file
    """
    if qdrant is None:
        return "ERRORE: Connessione Qdrant non disponibile"
    
    try:
        qdrant_filter = models.Filter(
            must=[
                models.FieldCondition(
                    key="filename",
                    match=models.MatchValue(value=filename)
                )
            ]
        )
        
        results, _ = qdrant.scroll(
            collection_name=COLLECTION_NAME,
            scroll_filter=qdrant_filter,
            limit=max_chunks,
            with_payload=["text", "chunk_index", "client_name", "doc_type"]
        )
        
        if not results:
            return f"File '{filename}' non trovato nel database."
        
        # Ordina per chunk_index se disponibile
        chunks = []
        metadata = {}
        
        for point in results:
            payload = point.payload
            text = payload.get("text", "")
            idx = payload.get("chunk_index", 0)
            chunks.append((idx, text))
            
            if not metadata:
                metadata = {
                    "tag": payload.get("client_name", ""),
                    "doc_type": payload.get("doc_type", "")
                }
        
        # Ordina e unisci
        chunks.sort(key=lambda x: x[0])
        full_text = "\n\n".join([c[1] for c in chunks])
        
        # Header informativo
        header = f"=== FILE: {filename} ===\n"
        header += f"Tag: {metadata.get('tag', 'N/A')} | Tipo: {metadata.get('doc_type', 'N/A')}\n"
        header += f"Chunks recuperati: {len(chunks)}\n"
        header += "=" * 50 + "\n\n"
        
        return header + full_text
    
    except Exception as e:
        return f"ERRORE: {str(e)}"


def search_semantic(query: str, tag_filter: Optional[str] = None, top_k: int = 10) -> List[Dict[str, Any]]:
    """
    Ricerca SEMANTICA nel database.
    
    Uso tipico da RLM:
        results = search_semantic("strategie marketing Nike", tag_filter="CLIENTE_NIKE", top_k=5)
        # Lista di risultati con score, fonte, contenuto
    
    Args:
        query: Cosa cercare
        tag_filter: Opzionale - limita la ricerca a un tag specifico
        top_k: Numero di risultati (default 10)
    
    Returns:
        Lista di dict con risultati ordinati per rilevanza
    """
    if qdrant is None:
        return [{"error": "Connessione Qdrant non disponibile"}]
    
    try:
        vector = encoder.encode(query).tolist()
        
        # Filtro opzionale
        qdrant_filter = None
        if tag_filter:
            tag_filter = tag_filter.upper().strip()
            qdrant_filter = models.Filter(
                must=[
                    models.FieldCondition(
                        key="client_name",
                        match=models.MatchValue(value=tag_filter)
                    )
                ]
            )
        
        hits = qdrant.search(
            collection_name=COLLECTION_NAME,
            query_vector=vector,
            query_filter=qdrant_filter,
            limit=top_k
        )
        
        if not hits:
            return [{"message": "Nessun risultato trovato"}]
        
        results = []
        for hit in hits:
            payload = hit.payload
            results.append({
                "score": round(hit.score, 3),
                "filename": payload.get("filename", "Unknown"),
                "tag": payload.get("client_name", "N/A"),
                "doc_type": payload.get("doc_type", ""),
                "content": payload.get("text", "")[:500] + "..." if len(payload.get("text", "")) > 500 else payload.get("text", "")
            })
        
        return results
    
    except Exception as e:
        return [{"error": str(e)}]


def search_by_keyword(keyword: str, tag_filter: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Ricerca per PAROLA CHIAVE esatta nel testo.
    
    Uso tipico da RLM:
        results = search_by_keyword("Nike", tag_filter="CHAT_AICLUSTER_PROJECT")
        # Trova tutti i chunks che contengono "Nike"
    
    Args:
        keyword: Parola da cercare (case-insensitive)
        tag_filter: Opzionale - limita a un tag specifico
    
    Returns:
        Lista di risultati che contengono la keyword
    """
    if qdrant is None:
        return [{"error": "Connessione Qdrant non disponibile"}]
    
    try:
        keyword_lower = keyword.lower()
        
        # Costruisci filtro
        qdrant_filter = None
        if tag_filter:
            tag_filter = tag_filter.upper().strip()
            qdrant_filter = models.Filter(
                must=[
                    models.FieldCondition(
                        key="client_name",
                        match=models.MatchValue(value=tag_filter)
                    )
                ]
            )
        
        # Scroll e filtra
        results = []
        offset = None
        
        while len(results) < 20:  # Massimo 20 risultati
            batch, offset = qdrant.scroll(
                collection_name=COLLECTION_NAME,
                scroll_filter=qdrant_filter,
                limit=100,
                offset=offset,
                with_payload=["text", "filename", "client_name", "doc_type"]
            )
            
            for point in batch:
                payload = point.payload
                text = payload.get("text", "")
                
                if keyword_lower in text.lower():
                    results.append({
                        "filename": payload.get("filename", "Unknown"),
                        "tag": payload.get("client_name", "N/A"),
                        "doc_type": payload.get("doc_type", ""),
                        "content": text[:300] + "..." if len(text) > 300 else text
                    })
                    
                    if len(results) >= 20:
                        break
            
            if offset is None:
                break
        
        return results if results else [{"message": f"Nessun risultato contenente '{keyword}'"}]
    
    except Exception as e:
        return [{"error": str(e)}]


def get_database_stats() -> Dict[str, Any]:
    """
    Statistiche complete del database.
    
    Uso tipico da RLM:
        stats = get_database_stats()
        # {'total_chunks': 500, 'total_files': 45, 'tags': {...}, ...}
    
    Returns:
        Dict con statistiche complete
    """
    if qdrant is None:
        return {"error": "Connessione Qdrant non disponibile"}
    
    try:
        info = qdrant.get_collection(COLLECTION_NAME)
        
        # Conta per tag e file
        tags_count = defaultdict(int)
        files_per_tag = defaultdict(set)
        doc_types = defaultdict(int)
        
        offset = None
        while True:
            results, offset = qdrant.scroll(
                collection_name=COLLECTION_NAME,
                limit=100,
                offset=offset,
                with_payload=["client_name", "filename", "doc_type"]
            )
            
            for point in results:
                if point.payload:
                    tag = point.payload.get("client_name", "UNKNOWN")
                    filename = point.payload.get("filename", "unknown")
                    doc_type = point.payload.get("doc_type", "N/A")
                    
                    tags_count[tag] += 1
                    files_per_tag[tag].add(filename)
                    doc_types[doc_type] += 1
            
            if offset is None:
                break
        
        return {
            "total_chunks": info.points_count,
            "total_files": sum(len(files) for files in files_per_tag.values()),
            "total_tags": len(tags_count),
            "tags": {
                tag: {
                    "chunks": count,
                    "files": len(files_per_tag[tag]),
                    "file_list": sorted(list(files_per_tag[tag]))
                }
                for tag, count in sorted(tags_count.items())
            },
            "doc_types": dict(doc_types)
        }
    
    except Exception as e:
        return {"error": str(e)}


def find_related_tags(keyword: str) -> List[str]:
    """
    Trova tag che potrebbero essere correlati a una keyword.
    
    Uso tipico da RLM:
        tags = find_related_tags("Nike")
        # ['CLIENTE_NIKE', 'CHAT_NIKE', 'PROGETTO_NIKE']
    
    Args:
        keyword: Parola chiave da cercare nei nomi dei tag
    
    Returns:
        Lista di tag che contengono la keyword
    """
    all_tags = list_all_tags()
    
    if "error" in all_tags:
        return []
    
    keyword_lower = keyword.lower()
    related = [tag for tag in all_tags.keys() if keyword_lower in tag.lower()]
    
    return sorted(related)


# ============================================
# FUNZIONE LEGACY (compatibilità)
# ============================================

def search_memory(query: str, client_filter: str = None, top_k: int = 7) -> str:
    """
    Funzione legacy per compatibilità con il vecchio codice.
    Usa search_semantic internamente.
    """
    results = search_semantic(query, client_filter, top_k)
    
    if not results or (len(results) == 1 and "error" in results[0]):
        return "SYSTEM: Nessun dato trovato nel database."
    
    # Formatta come stringa
    output = ["--- INIZIO DATI RECUPERATI ---"]
    output.append(f"Query: '{query}' | Filtro: {client_filter or 'nessuno'}\n")
    
    for i, r in enumerate(results, 1):
        if "error" in r or "message" in r:
            continue
        output.append(f"[{i}] Score: {r['score']}")
        output.append(f"Fonte: {r['filename']} | Tag: {r['tag']}")
        output.append(f"Contenuto: {r['content']}\n")
    
    output.append("--- FINE DATI RECUPERATI ---")
    
    return "\n".join(output)


# ============================================
# TEST
# ============================================
if __name__ == "__main__":
    print("\n" + "=" * 50)
    print("TEST TOOLS v5.0 - Intelligence Autonoma")
    print("=" * 50)
    
    if qdrant:
        print("\n1. Test list_all_tags():")
        tags = list_all_tags()
        print(f"   Tag trovati: {len(tags)}")
        for tag, count in list(tags.items())[:5]:
            print(f"   - {tag}: {count} chunks")
        
        print("\n2. Test get_database_stats():")
        stats = get_database_stats()
        print(f"   Chunks totali: {stats.get('total_chunks', 0)}")
        print(f"   File totali: {stats.get('total_files', 0)}")
        print(f"   Tag totali: {stats.get('total_tags', 0)}")
        
        print("\n3. Test find_related_tags('AICLUSTER'):")
        related = find_related_tags("AICLUSTER")
        print(f"   Tag correlati: {related}")
        
        if related:
            print(f"\n4. Test list_files_by_tag('{related[0]}'):")
            files = list_files_by_tag(related[0])
            for f in files[:3]:
                print(f"   - {f.get('filename', 'N/A')}: {f.get('chunks', 0)} chunks")
        
        print("\n5. Test search_semantic('progetto AI Cluster'):")
        results = search_semantic("progetto AI Cluster", top_k=3)
        for r in results[:3]:
            if "error" not in r and "message" not in r:
                print(f"   - [{r['score']}] {r['filename']}")
        
        print("\n" + "=" * 50)
        print("✅ Tutti i test completati!")
    else:
        print("❌ Connessione Qdrant non disponibile")

# =====================================================
# AGGIUNGI QUESTO A tools_v5.py (dopo le altre funzioni)
# =====================================================
# Tool per analisi diretta CSV/Excel via server Acer
# =====================================================

def analyze_tabular_file(filename: str, tag: str) -> str:
    """
    Analizza un file CSV/Excel direttamente dal server Acer.
    Restituisce statistiche e dati aggregati.
    
    Args:
        filename: Nome del file (es. "Report-senza-titolo (1).csv")
        tag: Tag associato (es. "DATA_EUROITALIA_METAADS")
    
    Returns:
        Stringa formattata con statistiche e dati
    """
    try:
        import requests
        
        # Chiama endpoint di analisi sul server Acer
        response = requests.post(
            f"{ACER_INGEST_URL.replace('/ingest', '/analyze-csv')}",
            data={"filename": filename, "tag": tag},
            timeout=30
        )
        
        if response.status_code == 200:
            data = response.json()
            
            # Formatta output
            output = f"=== ANALISI FILE: {filename} ===\n"
            output += f"Righe: {data.get('rows', 'N/A')}\n"
            output += f"Colonne: {', '.join(data.get('columns', []))}\n\n"
            
            # Statistiche numeriche
            if data.get('numeric_summary'):
                output += "--- STATISTICHE NUMERICHE ---\n"
                for col, stats in data['numeric_summary'].items():
                    output += f"\n{col}:\n"
                    output += f"  Somma: {stats.get('sum', 'N/A')}\n"
                    output += f"  Media: {stats.get('mean', 'N/A')}\n"
                    output += f"  Min: {stats.get('min', 'N/A')}\n"
                    output += f"  Max: {stats.get('max', 'N/A')}\n"
                    output += f"  Valori non nulli: {stats.get('non_null', 'N/A')}\n"
            
            # Sample data
            if data.get('sample_data'):
                output += "\n--- PRIME 5 RIGHE ---\n"
                for i, row in enumerate(data['sample_data'][:5], 1):
                    output += f"Riga {i}: {row}\n"
            
            return output
        else:
            return f"Errore: {response.status_code} - {response.text}"
    
    except Exception as e:
        return f"Errore analisi file: {str(e)}"


def get_raw_csv_data(filename: str, tag: str) -> str:
    """
    Scarica e legge il CSV raw dal server per analisi Python diretta.
    """
    try:
        import requests
        import pandas as pd
        from io import StringIO
        
        # Costruisci URL per file raw
        safe_filename = filename.replace(" ", "_")
        url = f"http://192.168.1.6:5000/raw-file/{tag}/{safe_filename}"
        
        response = requests.get(url, timeout=30)
        
        if response.status_code == 200:
            # Leggi come DataFrame
            if filename.endswith(".csv"):
                df = pd.read_csv(StringIO(response.text), encoding='utf-8-sig')
            else:
                df = pd.read_excel(response.content)
            
            # Restituisci info strutturate
            return {
                "dataframe": df,
                "columns": df.columns.tolist(),
                "rows": len(df),
                "success": True
            }
        else:
            return {"success": False, "error": f"HTTP {response.status_code}"}
    
    except Exception as e:
        return {"success": False, "error": str(e)}


# =====================================================
# ISTRUZIONI DI USO PER L'AI
# =====================================================
# 
# Nel context prompt, aggiungi:
#
# 9. `analyze_tabular_file(filename, tag)` → Analisi statistica di CSV/Excel
#    Restituisce somme, medie, conteggi per colonne numeriche
#
# 10. `get_raw_csv_data(filename, tag)` → Scarica DataFrame pandas
#     Per analisi Python avanzate su dati tabulari
#
# Esempio uso:
# ```repl
# # Per analisi veloce
# stats = analyze_tabular_file("Report-senza-titolo (1).csv", "DATA_EUROITALIA_METAADS")
# print(stats)
#
# # Per analisi Python avanzata
# data = get_raw_csv_data("Report-senza-titolo (1).csv", "DATA_EUROITALIA_METAADS")
# if data["success"]:
#     df = data["dataframe"]
#     total_leads = df["Risultati"].dropna().astype(float).sum()
#     print(f"Lead totali: {total_leads}")
# ```