# -*- coding: utf-8 -*-
"""
RLM REPL - VERSIONE FIXATA v2
=============================
Fix principale: I tools iniettati NON vengono più persi quando si chiama completion()

CAMBIAMENTI:
1. setup_context() non ricrea il REPL se esiste già
2. Aggiunto metodo inject_tools() direttamente su RLM_REPL
3. completion() NON chiama setup_context() se già fatto
"""

from typing import Dict, List, Optional, Any 

from rlm import RLM
from rlm.repl import REPLEnv
from rlm.utils.llm import OpenAIClient
from rlm.utils.prompts import DEFAULT_QUERY, next_action_prompt, build_system_prompt
import rlm.utils.utils as utils

from rlm.logger.root_logger import ColorfulLogger
from rlm.logger.repl_logger import REPLEnvLogger


class RLM_REPL(RLM):
    """
    LLM Client that can handle long contexts by recursively calling itself.
    
    VERSIONE FIXATA v2:
    - I tools iniettati persistono tra le chiamate
    - Gestione context overflow
    - Fix FINAL_VAR
    """
    
    def __init__(self, 
                 api_key: Optional[str] = None, 
                 model: str = "qwen-max",
                 recursive_model: str = "qwen-max",
                 max_iterations: int = 15,
                 depth: int = 0,
                 enable_logging: bool = True,
                 max_context_tokens: int = 25000,
                 ):
        self.api_key = api_key
        self.model = model
        self.recursive_model = recursive_model
        self.llm = OpenAIClient(api_key, model)
        
        self.repl_env = None
        self.depth = depth
        self._max_iterations = max_iterations
        self._max_context_tokens = max_context_tokens
        
        # Logger
        self.logger = ColorfulLogger(enabled=enable_logging)
        self.repl_env_logger = REPLEnvLogger(enabled=enable_logging)
        
        self.messages = []
        self.query = None
        self._iteration_count = 0
        self._context_initialized = False  # NUOVO: traccia se il context e' gia' stato impostato
        self._injected_tools = {}  # NUOVO: salva i tools per re-iniezione se necessario
    
    def inject_tools(self, tools_dict: dict):
        """
        Inietta tools nel REPL environment.
        I tools vengono salvati e re-iniettati se il REPL viene ricreato.
        
        Args:
            tools_dict: Dizionario {nome_tool: funzione}
        """
        self._injected_tools.update(tools_dict)
        
        if self.repl_env:
            self.repl_env.inject_tools(tools_dict)
            self.logger.log_tool_execution("INJECT_TOOLS", 
                f"Iniettati {len(tools_dict)} tools: {list(tools_dict.keys())}")
    
    def setup_context(self, context: List[str] | str | List[Dict[str, str]], query: Optional[str] = None):
        """
        Setup the context for the RLMClient.
        
        NOTA: Se il REPL esiste gia' e ha tools iniettati, NON lo ricrea.
        """
        if query is None:
            query = DEFAULT_QUERY

        self.query = query
        self.logger.log_query_start(query)

        # Inizializza messaggi
        self.messages = build_system_prompt()
        self.logger.log_initial_messages(self.messages)
        
        # NUOVO: Se il REPL esiste gia' con tools, aggiorna solo il context
        if self.repl_env is not None and self._injected_tools:
            # Aggiorna solo il context senza ricreare il REPL
            context_data, context_str = utils.convert_context_for_repl(context)
            self.repl_env.load_context(context_data, context_str)
            self.logger.log_tool_execution("CONTEXT_UPDATE", 
                "Context aggiornato senza ricreare REPL (tools preservati)")
        else:
            # Crea nuovo REPL
            context_data, context_str = utils.convert_context_for_repl(context)
            
            self.repl_env = REPLEnv(
                context_json=context_data, 
                context_str=context_str, 
                recursive_model=self.recursive_model,
            )
            
            # Re-inietta i tools se erano stati salvati
            if self._injected_tools:
                self.repl_env.inject_tools(self._injected_tools)
                self.logger.log_tool_execution("TOOLS_RESTORED", 
                    f"Tools re-iniettati: {list(self._injected_tools.keys())}")
        
        self._context_initialized = True
        return self.messages

    def _check_context_size(self) -> bool:
        """
        Verifica se il contesto e' troppo grande e lo tronca se necessario.
        """
        total_text = "".join(m.get("content", "") for m in self.messages)
        estimated_tokens = len(total_text) // 4
        
        if estimated_tokens > self._max_context_tokens:
            self.logger.log_tool_execution(
                "CONTEXT_OVERFLOW", 
                f"Contesto troppo grande ({estimated_tokens} tokens), troncamento..."
            )
            self.messages = utils.truncate_messages_if_needed(
                self.messages, 
                self._max_context_tokens
            )
            return True
        return False

    def completion(self, context: List[str] | str | List[Dict[str, str]], query: Optional[str] = None) -> str:
        """
        Esegue una query con RLM.
        
        NOTA: Se setup_context() e' gia' stato chiamato, NON lo richiama
        per preservare i tools iniettati.
        """
        # NUOVO: Non ricreare il context se gia' inizializzato
        if not self._context_initialized:
            self.messages = self.setup_context(context, query)
        else:
            # Aggiorna solo la query se il context esiste gia'
            if query is not None:
                self.query = query
            self.logger.log_query_start(self.query or "")
        
        self._iteration_count = 0
        
        # Main loop
        for iteration in range(self._max_iterations):
            self._iteration_count = iteration + 1
            
            # Check context size
            self._check_context_size()
            
            try:
                # Query root LM
                response = self.llm.completion(
                    self.messages + [next_action_prompt(self.query, iteration)]
                )
            except Exception as e:
                error_msg = str(e)
                if "30720" in error_msg or "length" in error_msg.lower():
                    self.logger.log_tool_execution("ERROR", f"Context overflow: {error_msg}")
                    self.messages = utils.truncate_messages_if_needed(
                        self.messages, 
                        self._max_context_tokens // 2
                    )
                    try:
                        response = self.llm.completion(
                            self.messages + [next_action_prompt(self.query, iteration)]
                        )
                    except Exception as e2:
                        self.logger.log_tool_execution("FATAL_ERROR", str(e2))
                        return f"Errore critico: {str(e2)}"
                else:
                    self.logger.log_tool_execution("ERROR", error_msg)
                    return f"Errore nella generazione: {error_msg}"
            
            # Check for code blocks
            code_blocks = utils.find_code_blocks(response)
            self.logger.log_model_response(response, has_tool_calls=code_blocks is not None)
            
            # Process code execution
            if code_blocks is not None:
                self.messages = utils.process_code_execution(
                    response, self.messages, self.repl_env, 
                    self.repl_env_logger, self.logger
                )
            else:
                if len(response) > 5000:
                    response = response[:5000] + "... [RISPOSTA TRONCATA]"
                assistant_message = {"role": "assistant", "content": response}
                self.messages.append(assistant_message)
            
            # Check for final answer
            final_answer = utils.check_for_final_answer(
                response, self.repl_env, self.logger,
            )

            if final_answer:
                # Verifica che non sia solo il nome della variabile
                if final_answer in ['final_answer', 'final_summary', 'answer', 'result', 'final_analysis']:
                    if self.repl_env and self.repl_env.locals:
                        if final_answer in self.repl_env.locals:
                            actual_value = self.repl_env.locals[final_answer]
                            if isinstance(actual_value, str) and len(actual_value) > len(final_answer):
                                self.logger.log_tool_execution("FINAL_FIX", 
                                    f"Recuperato valore reale da '{final_answer}'")
                                final_answer = actual_value
                
                self.logger.log_final_response(final_answer)
                return final_answer

        # Max iterations - forza risposta finale
        self.logger.log_tool_execution("MAX_ITERATIONS", f"Raggiunte {self._max_iterations} iterazioni")
        
        self.messages = utils.truncate_messages_if_needed(self.messages, self._max_context_tokens // 2)
        self.messages.append(next_action_prompt(self.query, iteration, final_answer=True))
        
        try:
            final_answer = self.llm.completion(self.messages)
        except Exception as e:
            minimal_messages = [
                {"role": "system", "content": "Fornisci una risposta finale in italiano."},
                {"role": "user", "content": f"Query: {self.query}\n\nRispondi in modo completo."}
            ]
            try:
                final_answer = self.llm.completion(minimal_messages)
            except:
                final_answer = "Errore: impossibile completare la richiesta."
        
        self.logger.log_final_response(final_answer)
        return final_answer
    
    def cost_summary(self) -> Dict[str, Any]:
        """Get the cost summary."""
        return {
            "iterations": self._iteration_count,
            "note": "Cost tracking not fully implemented"
        }

    def reset(self):
        """Reset completo - REPL, messaggi, tools."""
        self.repl_env = None
        self.messages = []
        self.query = None
        self._iteration_count = 0
        self._context_initialized = False
        self._injected_tools = {}  # Resetta anche i tools


if __name__ == "__main__":
    pass
