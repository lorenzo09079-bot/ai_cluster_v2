# -*- coding: utf-8 -*-
"""
Server Ingest v3.0 - NO CHUNKING (Ottimizzato per RLM)
Per Acer (Debian) - Agency OS

FILOSOFIA:
RLM è progettato per gestire documenti enormi (500K+ caratteri).
Il chunking preventivo DANNEGGIA le analisi perché:
1. Frammenta tabelle CSV/Excel (righe tagliate a metà)
2. Perde contesto tra parti del documento
3. Forza una struttura arbitraria invece di lasciare RLM decidere

QUESTO SERVER:
- Estrae il testo COMPLETO dal documento
- Lo salva come SINGOLA ENTRY in Qdrant
- RLM chunkerà intelligentemente in base alla query specifica

INSTALLAZIONE:
pip install fastapi uvicorn qdrant-client sentence-transformers pymupdf python-docx pandas openpyxl

CONFIGURAZIONE:
- Modifica config.py per gli IP corretti
- Oppure modifica le costanti sotto
"""
import os
import uvicorn
import uuid
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from qdrant_client import QdrantClient
from qdrant_client.http import models
from sentence_transformers import SentenceTransformer
import fitz  # PyMuPDF
import pandas as pd
import docx
from datetime import datetime
from typing import Optional
import json

# --- CONFIGURAZIONE ---
app = FastAPI(title="Agency OS Ingester v3.0 (No Chunking)")

# Prova a importare config.py, altrimenti usa valori default
try:
    from config import ASUS_IP, QDRANT_PORT, COLLECTION_NAME, ENCODER_MODEL
    IP_ZENBOOK = ASUS_IP
    PORT_ZENBOOK = QDRANT_PORT
    MODEL_NAME = ENCODER_MODEL
except ImportError:
    # Fallback se config.py non è disponibile
    IP_ZENBOOK = "192.168.1.6"
    PORT_ZENBOOK = 6333
    COLLECTION_NAME = "agenzia_memory"
    MODEL_NAME = "all-MiniLM-L6-v2"

print("=" * 60)
print("Agency OS Ingester v3.0 - NO CHUNKING (RLM Optimized)")
print("=" * 60)
print(f"Qdrant: {IP_ZENBOOK}:{PORT_ZENBOOK}")
print(f"Collection: {COLLECTION_NAME}")
print("")
print("⚡ MODALITÀ: Documenti interi (RLM gestisce il chunking)")
print("=" * 60)
print("Inizializzazione...")

encoder = SentenceTransformer(MODEL_NAME)
qdrant = QdrantClient(host=IP_ZENBOOK, port=PORT_ZENBOOK, check_compatibility=False)

print("✅ Server Pronto!")
print("=" * 60)


# --- ESTRAZIONE TESTO (COMPLETO, SENZA CHUNKING) ---

def extract_pdf(file_path: str) -> dict:
    """
    Estrae testo completo da PDF.
    Restituisce dict con text e metadata.
    """
    text_parts = []
    total_pages = 0
    
    with fitz.open(file_path) as doc:
        total_pages = len(doc)
        for page_num, page in enumerate(doc, 1):
            page_text = page.get_text().strip()
            if page_text:
                text_parts.append(f"--- Pagina {page_num} ---\n{page_text}")
    
    return {
        "text": "\n\n".join(text_parts),
        "metadata": {
            "pages": total_pages,
            "format": "pdf"
        }
    }


def extract_docx(file_path: str) -> dict:
    """
    Estrae testo completo da Word.
    """
    doc = docx.Document(file_path)
    paragraphs = []
    
    for para in doc.paragraphs:
        if para.text.strip():
            paragraphs.append(para.text.strip())
    
    # Estrai anche tabelle se presenti
    tables_text = []
    for i, table in enumerate(doc.tables):
        table_rows = []
        for row in table.rows:
            row_text = " | ".join(cell.text.strip() for cell in row.cells)
            table_rows.append(row_text)
        if table_rows:
            tables_text.append(f"[Tabella {i+1}]\n" + "\n".join(table_rows))
    
    full_text = "\n\n".join(paragraphs)
    if tables_text:
        full_text += "\n\n--- TABELLE ---\n" + "\n\n".join(tables_text)
    
    return {
        "text": full_text,
        "metadata": {
            "paragraphs": len(paragraphs),
            "tables": len(doc.tables),
            "format": "docx"
        }
    }


def extract_text_file(file_path: str) -> dict:
    """
    Estrae contenuto da file di testo (txt, md, py, json, etc.)
    """
    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        content = f.read()
    
    lines = content.count("\n") + 1
    
    return {
        "text": content,
        "metadata": {
            "lines": lines,
            "format": "text"
        }
    }


def extract_tabular(file_path: str, filename: str) -> dict:
    """
    Estrae dati da CSV/Excel SENZA CHUNKING.
    
    IMPORTANTE: Mantiene la tabella INTEGRA per RLM.
    RLM può gestire tabelle enormi e chunkarle intelligentemente.
    """
    # Carica il file
    if filename.endswith(".csv"):
        df = pd.read_csv(file_path, dtype=str)
    else:
        df = pd.read_excel(file_path, dtype=str)
    
    df.fillna("", inplace=True)
    
    rows, cols = df.shape
    columns = df.columns.tolist()
    
    # FORMATO 1: Testo strutturato leggibile
    # Questo permette a RLM di capire la struttura
    text_parts = []
    
    # Header descrittivo
    text_parts.append(f"TABELLA DATI: {filename}")
    text_parts.append(f"Dimensioni: {rows} righe × {cols} colonne")
    text_parts.append(f"Colonne: {', '.join(columns)}")
    text_parts.append("")
    text_parts.append("=" * 60)
    text_parts.append("DATI:")
    text_parts.append("=" * 60)
    
    # Ogni riga come record completo
    for idx, row in df.iterrows():
        row_parts = []
        for col in columns:
            val = str(row[col]).strip()
            if val and val.lower() not in ["nan", "n/a", "none", ""]:
                row_parts.append(f"{col}: {val}")
        
        if row_parts:
            text_parts.append(f"\n[Riga {idx + 1}]")
            text_parts.append("; ".join(row_parts))
    
    # FORMATO 2: JSON strutturato (salvato nei metadata)
    # Utile se RLM vuole processare programmaticamente
    json_data = df.to_dict(orient="records")
    
    return {
        "text": "\n".join(text_parts),
        "metadata": {
            "rows": rows,
            "columns": cols,
            "column_names": columns,
            "format": "tabular",
            "json_preview": json.dumps(json_data[:5], ensure_ascii=False) if rows > 5 else json.dumps(json_data, ensure_ascii=False)
        }
    }


def extract_document(file_path: str, filename: str) -> dict:
    """
    Router principale per l'estrazione.
    Restituisce sempre: {"text": str, "metadata": dict}
    """
    filename_lower = filename.lower()
    
    try:
        if filename_lower.endswith(".pdf"):
            return extract_pdf(file_path)
        
        elif filename_lower.endswith(".docx"):
            return extract_docx(file_path)
        
        elif filename_lower.endswith((".xlsx", ".xls", ".csv")):
            return extract_tabular(file_path, filename)
        
        elif filename_lower.endswith((".txt", ".md", ".py", ".json", ".js", ".html", ".css", ".xml", ".yaml", ".yml")):
            return extract_text_file(file_path)
        
        else:
            # Prova come file di testo generico
            try:
                return extract_text_file(file_path)
            except:
                return {
                    "text": "",
                    "metadata": {"error": "Formato non supportato", "format": "unknown"}
                }
    
    except Exception as e:
        return {
            "text": "",
            "metadata": {"error": str(e), "format": "error"}
        }


# --- ENDPOINT PRINCIPALE ---

@app.post("/ingest")
async def ingest_document(
    file: UploadFile = File(...),
    client_name: str = Form(...),
    doc_type: str = Form(...)
):
    """
    Indicizza un documento INTERO nel database vettoriale.
    
    NESSUN CHUNKING - RLM gestirà la suddivisione quando serve.
    
    Parametri:
    - file: Il documento (PDF, DOCX, TXT, XLSX, CSV, MD, etc.)
    - client_name: Tag/categoria (es. RESEARCH_ADS, CLIENT_NIKE, CHAT_NIKE)
    - doc_type: Tipo documento (Strategia, Ricerca, Meeting, Report, Chat History)
    """
    print(f"\n{'='*60}")
    print(f"📄 INGEST (v3.0 - No Chunking): {file.filename}")
    print(f"🏷️  Tag: {client_name} | Tipo: {doc_type}")
    
    # Normalizza il tag
    tag = client_name.strip().upper().replace(" ", "_")
    
    # Salva file temporaneo
    temp_filename = f"temp_{uuid.uuid4()}_{file.filename}"
    
    try:
        # Salva file
        with open(temp_filename, "wb") as buffer:
            content = await file.read()
            buffer.write(content)
        
        # Estrai documento COMPLETO
        result = extract_document(temp_filename, file.filename)
        text = result["text"]
        doc_metadata = result["metadata"]
        
        if not text or len(text) < 10:
            raise HTTPException(status_code=400, detail="File vuoto o non leggibile")
        
        print(f"📊 Testo estratto: {len(text):,} caratteri")
        print(f"📋 Metadata: {doc_metadata}")
        
        # Genera embedding
        # NOTA: Per documenti molto lunghi, l'embedding rappresenta
        # una "firma semantica" generale. RLM userà il testo completo.
        
        # Trunca per embedding se necessario (limite del modello)
        text_for_embedding = text[:8000] if len(text) > 8000 else text
        vector = encoder.encode(text_for_embedding).tolist()
        
        # Timestamp
        timestamp = datetime.now().isoformat()
        
        # Payload COMPLETO - documento intero
        payload = {
            # === CONTENUTO PRINCIPALE ===
            "text": text,  # Documento INTERO
            "filename": file.filename,
            
            # === TAG E CLASSIFICAZIONE ===
            "client_name": tag,
            "client": tag,  # Compatibilità legacy
            "doc_type": doc_type,
            
            # === METADATA ===
            "date": timestamp,
            "char_count": len(text),
            "word_count": len(text.split()),
            
            # Metadata specifici del formato
            **{f"doc_{k}": v for k, v in doc_metadata.items()},
            
            # === FLAG ===
            "chunked": False,  # Indica che NON è chunkato
            "version": "v3.0"
        }
        
        # Crea punto Qdrant
        point = models.PointStruct(
            id=str(uuid.uuid4()),
            vector=vector,
            payload=payload
        )
        
        # Upsert
        qdrant.upsert(collection_name=COLLECTION_NAME, points=[point])
        
        print(f"✅ Indicizzato come DOCUMENTO INTERO (1 entry)")
        print(f"{'='*60}\n")
        
        return {
            "status": "success",
            "filename": file.filename,
            "tag": tag,
            "mode": "full_document",  # Indica che è documento intero
            "chunks": 1,  # Sempre 1 (documento intero)
            "characters": len(text),
            "words": len(text.split()),
            "metadata": doc_metadata
        }
    
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ ERRORE: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
    
    finally:
        # Pulizia
        if os.path.exists(temp_filename):
            os.remove(temp_filename)


# --- ENDPOINT UTILITÀ ---

@app.get("/health")
async def health_check():
    """Verifica stato del server."""
    try:
        info = qdrant.get_collection(COLLECTION_NAME)
        qdrant_ok = True
        points = info.points_count
    except:
        qdrant_ok = False
        points = 0
    
    return {
        "status": "healthy" if qdrant_ok else "degraded",
        "version": "3.0",
        "mode": "no_chunking",
        "qdrant_connected": qdrant_ok,
        "total_documents": points
    }


@app.get("/stats")
async def get_stats():
    """Statistiche del database."""
    try:
        info = qdrant.get_collection(COLLECTION_NAME)
        
        # Scroll per contare documenti per tag
        results = qdrant.scroll(
            collection_name=COLLECTION_NAME,
            limit=10000,  # Aumentato perché ora 1 doc = 1 entry
            with_payload=True,
            with_vectors=False
        )
        
        tags_count = {}
        total_chars = 0
        chunked_docs = 0
        full_docs = 0
        
        for point in results[0]:
            tag = point.payload.get("client_name", "UNKNOWN")
            tags_count[tag] = tags_count.get(tag, 0) + 1
            total_chars += point.payload.get("char_count", 0)
            
            if point.payload.get("chunked", True):  # Default True per vecchi doc
                chunked_docs += 1
            else:
                full_docs += 1
        
        return {
            "collection": COLLECTION_NAME,
            "total_entries": info.points_count,
            "total_characters": total_chars,
            "documents": {
                "full_documents": full_docs,
                "chunked_documents": chunked_docs,
                "note": "full_documents = v3.0, chunked_documents = versioni precedenti"
            },
            "tags": {tag: count for tag, count in sorted(tags_count.items())}
        }
    
    except Exception as e:
        return {"error": str(e)}


@app.delete("/cleanup_chunks")
async def cleanup_old_chunks(confirm: bool = False):
    """
    Utility per rimuovere vecchi documenti chunkati.
    
    ATTENZIONE: Operazione distruttiva!
    Usa confirm=true per eseguire effettivamente.
    
    Dopo questa operazione, dovrai re-ingestire i documenti con v3.0
    """
    if not confirm:
        return {
            "warning": "Questa operazione rimuoverà TUTTI i documenti chunkati!",
            "action": "Aggiungi ?confirm=true all'URL per procedere",
            "tip": "Prima fai backup o assicurati di avere i file originali"
        }
    
    try:
        # Trova tutti i documenti chunkati (hanno chunk_index o total_chunks > 1)
        results = qdrant.scroll(
            collection_name=COLLECTION_NAME,
            limit=10000,
            with_payload=True,
            with_vectors=False,
            scroll_filter=models.Filter(
                should=[
                    models.FieldCondition(
                        key="chunked",
                        match=models.MatchValue(value=True)
                    ),
                    models.FieldCondition(
                        key="total_chunks",
                        range=models.Range(gt=1)
                    )
                ]
            )
        )
        
        ids_to_delete = [str(point.id) for point in results[0]]
        
        if ids_to_delete:
            qdrant.delete(
                collection_name=COLLECTION_NAME,
                points_selector=models.PointIdsList(points=ids_to_delete)
            )
        
        return {
            "status": "success",
            "deleted": len(ids_to_delete),
            "note": "Ora re-ingestisci i documenti con v3.0"
        }
    
    except Exception as e:
        return {"error": str(e)}


@app.get("/")
async def root():
    """Homepage."""
    return {
        "name": "Agency OS Ingester",
        "version": "3.0",
        "mode": "NO CHUNKING - RLM Optimized",
        "description": "Salva documenti INTERI. RLM gestisce il chunking quando serve.",
        "endpoints": {
            "POST /ingest": "Carica e indicizza un documento INTERO",
            "GET /health": "Stato del server",
            "GET /stats": "Statistiche database",
            "DELETE /cleanup_chunks?confirm=true": "Rimuove vecchi doc chunkati"
        }
    }


# --- MAIN ---
if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=5000)
