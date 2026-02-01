"""
REPL Environment for RLM - VERSIONE CORRETTA v3
Fix per FINAL_VAR che non funzionava correttamente
"""

import sys
import io
import threading
import json
import tempfile
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Optional

from rlm import RLM


class Sub_RLM(RLM):
    """Recursive LLM client for REPL environment with fixed configuration."""
    
    def __init__(self, model: str = "qwen-plus"):
        self.api_key = os.getenv("DASHSCOPE_API_KEY") or os.getenv("OPENAI_API_KEY")
        if not self.api_key:
            raise ValueError("DASHSCOPE_API_KEY or OPENAI_API_KEY environment variable is required")
        
        self.model = model
        
        from rlm.utils.llm import OpenAIClient
        self.client = OpenAIClient(api_key=self.api_key, model=model)
    
    def completion(self, prompt) -> str:
        """Simple LM query for sub-LM call."""
        try:
            response = self.client.completion(
                messages=prompt,
                timeout=300
            )
            return response
        except Exception as e:
            error_msg = f"Error making LLM query: {str(e)}"
            return error_msg
    
    def cost_summary(self) -> dict[str, float]:
        raise NotImplementedError("Cost tracking is not implemented for the Sub-RLM.")
    
    def reset(self):
        raise NotImplementedError("Reset is not implemented for the Sub-RLM.")


@dataclass
class REPLResult:
    stdout: str
    stderr: str
    locals: dict
    execution_time: float

    def __init__(self, stdout: str, stderr: str, locals: dict, execution_time: float = None):
        self.stdout = stdout
        self.stderr = stderr
        self.locals = locals
        self.execution_time = execution_time
    
    def __str__(self):
        return f"REPLResult(stdout={self.stdout}, stderr={self.stderr}, locals={self.locals}, execution_time={self.execution_time})"


class REPLEnv:
    def __init__(
        self,
        recursive_model: str = "qwen-plus",
        context_json: Optional[dict | list] = None,
        context_str: Optional[str] = None,
        setup_code: str = None,
    ):
        self.original_cwd = os.getcwd()
        self.temp_dir = tempfile.mkdtemp(prefix="repl_env_")
        
        # Initialize Sub-RLM
        self.sub_rlm: RLM = Sub_RLM(model=recursive_model)
        
        # Create safe globals with built-ins
        self.globals = {
            '__builtins__': {
                'print': print, 'len': len, 'str': str, 'int': int, 'float': float,
                'list': list, 'dict': dict, 'set': set, 'tuple': tuple, 'bool': bool,
                'type': type, 'isinstance': isinstance, 'enumerate': enumerate,
                'zip': zip, 'map': map, 'filter': filter, 'sorted': sorted,
                'min': min, 'max': max, 'sum': sum, 'abs': abs, 'round': round,
                'chr': chr, 'ord': ord, 'hex': hex, 'bin': bin, 'oct': oct,
                'repr': repr, 'ascii': ascii, 'format': format,
                '__import__': __import__,
                'open': open,
                'any': any, 'all': all, 'hasattr': hasattr, 'getattr': getattr,
                'setattr': setattr, 'delattr': delattr, 'dir': dir, 'vars': vars,
                'range': range, 'reversed': reversed, 'slice': slice,
                'iter': iter, 'next': next, 'pow': pow, 'divmod': divmod,
                'complex': complex, 'bytes': bytes, 'bytearray': bytearray,
                'memoryview': memoryview, 'hash': hash, 'id': id,
                'callable': callable, 'issubclass': issubclass, 'super': super,
                'property': property, 'staticmethod': staticmethod,
                'classmethod': classmethod, 'object': object,
                'BaseException': BaseException, 'Exception': Exception,
                'ValueError': ValueError, 'TypeError': TypeError,
                'KeyError': KeyError, 'IndexError': IndexError,
                'AttributeError': AttributeError, 'FileNotFoundError': FileNotFoundError,
                'OSError': OSError, 'IOError': IOError, 'RuntimeError': RuntimeError,
                'NameError': NameError, 'ImportError': ImportError,
                'StopIteration': StopIteration, 'GeneratorExit': GeneratorExit,
                'SystemExit': SystemExit, 'KeyboardInterrupt': KeyboardInterrupt,
                'ArithmeticError': ArithmeticError, 'LookupError': LookupError,
                'AssertionError': AssertionError, 'NotImplementedError': NotImplementedError,
                'Warning': Warning, 'UserWarning': UserWarning,
                'DeprecationWarning': DeprecationWarning, 'SyntaxWarning': SyntaxWarning,
                'RuntimeWarning': RuntimeWarning, 'FutureWarning': FutureWarning,
                # Blocked
                'input': None, 'eval': None, 'exec': None, 'compile': None,
                'globals': None, 'locals': None,
            }
        }
        self.locals = {}
        self._lock = threading.Lock()
        self.stdout_buffer = io.StringIO()
        self.stderr_buffer = io.StringIO()

        # Load context
        self.load_context(context_json, context_str)
        
        # Add llm_query function
        def llm_query(prompt: str) -> str:
            """Query the LLM with the given prompt."""
            return self.sub_rlm.completion(prompt)
        
        self.globals['llm_query'] = llm_query
        
        # ============================================
        # FIX: FINAL function - riceve direttamente il valore
        # ============================================
        def final_answer(value) -> str:
            """
            Restituisce il valore passato come risposta finale.
            Uso: FINAL(mia_variabile) oppure FINAL("testo diretto")
            
            Questa è la funzione CORRETTA da usare per le risposte finali.
            """
            result = str(value)
            # Stampa anche il risultato così appare nell'output
            print(repr(result))
            return result
        
        self.globals['FINAL'] = final_answer
        
        # ============================================
        # FINAL_VAR - Manteniamo per compatibilità ma con fix
        # ============================================
        def final_var(variable_name) -> str:
            """
            Cerca di restituire una variabile per nome.
            
            NOTA: Questa funzione ha limitazioni intrinseche di Python.
            Quando scrivi FINAL_VAR(mia_var), Python prima valuta mia_var
            e passa il suo VALORE, non il nome "mia_var".
            
            Per questo motivo, se riceve un valore non-stringa, lo restituisce direttamente.
            Se riceve una stringa, prova a cercarla come nome di variabile.
            
            CONSIGLIO: Usa FINAL(variabile) invece di FINAL_VAR("nome_variabile")
            """
            # Se non è una stringa, è già il valore - restituiscilo
            if not isinstance(variable_name, str):
                result = str(variable_name)
                print(repr(result))
                return result
            
            # Se è una stringa, potrebbe essere:
            # 1. Il nome di una variabile (es. "summary")
            # 2. Direttamente il contenuto (es. il testo del riassunto)
            
            clean_name = variable_name.strip().strip('"').strip("'").strip()
            
            # Prima prova a cercare come nome di variabile
            if clean_name in self.locals:
                result = str(self.locals[clean_name])
                print(repr(result))
                return result
            elif clean_name in self.globals:
                result = str(self.globals[clean_name])
                print(repr(result))
                return result
            
            # Se la stringa è molto lunga (>100 char), probabilmente è già il contenuto
            if len(variable_name) > 100:
                result = variable_name
                print(repr(result))
                return result
            
            # Altrimenti restituisci errore
            return f"Error: Variable '{clean_name}' not found in REPL environment"
        
        self.globals['FINAL_VAR'] = final_var
        
        # Run setup code if provided
        if setup_code:
            self.code_execution(setup_code)
    
    def load_context(self, context_json: Optional[dict | list] = None, context_str: Optional[str] = None):
        """Load context into the REPL environment."""
        if context_json is not None:
            context_path = os.path.join(self.temp_dir, "context.json")
            with open(context_path, "w", encoding="utf-8") as f:
                json.dump(context_json, f, indent=2, ensure_ascii=False)
            context_code = (
                f"import json\n"
                f"with open(r'{context_path}', 'r', encoding='utf-8') as f:\n"
                f"    context = json.load(f)\n"
            )
            self.code_execution(context_code)
        
        if context_str is not None:
            context_path = os.path.join(self.temp_dir, "context.txt")
            with open(context_path, "w", encoding="utf-8") as f:
                f.write(context_str)
            context_code = (
                f"with open(r'{context_path}', 'r', encoding='utf-8') as f:\n"
                f"    context = f.read()\n"
            )
            self.code_execution(context_code)
    
    def inject_tools(self, tools_dict: dict):
        """
        Inject external tools into the REPL environment.
        
        Args:
            tools_dict: Dictionary mapping tool names to callable functions
                       Example: {'search_memory': search_func, 'list_tags': list_func}
        """
        for name, func in tools_dict.items():
            self.globals[name] = func
            self.locals[name] = func
    
    def __del__(self):
        """Clean up temporary directory when object is destroyed."""
        try:
            import shutil
            shutil.rmtree(self.temp_dir)
        except:
            pass
    
    @contextmanager
    def _capture_output(self):
        """Thread-safe context manager to capture stdout/stderr."""
        with self._lock:
            old_stdout = sys.stdout
            old_stderr = sys.stderr
            stdout_buffer = io.StringIO()
            stderr_buffer = io.StringIO()
            try:
                sys.stdout = stdout_buffer
                sys.stderr = stderr_buffer
                yield stdout_buffer, stderr_buffer
            finally:
                sys.stdout = old_stdout
                sys.stderr = old_stderr
    
    @contextmanager
    def _temp_working_directory(self):
        """Context manager to temporarily change working directory."""
        old_cwd = os.getcwd()
        try:
            os.chdir(self.temp_dir)
            yield
        finally:
            os.chdir(old_cwd)
    
    def code_execution(self, code) -> REPLResult:
        """Execute code in the REPL environment."""
        start_time = time.time()
        with self._capture_output() as (stdout_buffer, stderr_buffer):
            with self._temp_working_directory():
                try:
                    lines = code.split('\n')
                    import_lines = []
                    other_lines = []
                    
                    for line in lines:
                        if line.strip().startswith(('import ', 'from ')) and not line.strip().startswith('#'):
                            import_lines.append(line)
                        else:
                            other_lines.append(line)
                    
                    # Execute imports first
                    if import_lines:
                        import_code = '\n'.join(import_lines)
                        exec(import_code, self.globals, self.globals)
                    
                    # Execute rest of code
                    if other_lines:
                        other_code = '\n'.join(other_lines)
                        combined_namespace = {**self.globals, **self.locals}
                        
                        non_comment_lines = [line for line in other_lines if line.strip() and not line.strip().startswith('#')]
                        
                        if non_comment_lines:
                            last_line = non_comment_lines[-1].strip()
                            
                            is_expression = (
                                not last_line.startswith(('import ', 'from ', 'def ', 'class ', 'if ', 'for ', 'while ', 'try:', 'with ', 'return ', 'yield ', 'break', 'continue', 'pass')) and
                                '=' not in last_line.split('#')[0] and
                                not last_line.endswith(':') and
                                not last_line.startswith('print(') and
                                not last_line.startswith('FINAL')  # Don't auto-print FINAL calls
                            )
                            
                            if is_expression:
                                try:
                                    if len(non_comment_lines) > 1:
                                        last_line_start = -1
                                        for i, line in enumerate(other_lines):
                                            if line.strip() == last_line:
                                                last_line_start = i
                                                break
                                        
                                        if last_line_start > 0:
                                            statements_code = '\n'.join(other_lines[:last_line_start])
                                            exec(statements_code, combined_namespace, combined_namespace)
                                    
                                    result = eval(last_line, combined_namespace, combined_namespace)
                                    if result is not None:
                                        print(repr(result))
                                except:
                                    exec(other_code, combined_namespace, combined_namespace)
                            else:
                                exec(other_code, combined_namespace, combined_namespace)
                        else:
                            exec(other_code, combined_namespace, combined_namespace)
                        
                        # Update locals
                        for key, value in combined_namespace.items():
                            if key not in self.globals:
                                self.locals[key] = value
                    
                    stdout_content = stdout_buffer.getvalue()
                    stderr_content = stderr_buffer.getvalue()
                except Exception as e:
                    stderr_content = stderr_buffer.getvalue() + str(e)
                    stdout_content = stdout_buffer.getvalue()
        
        end_time = time.time()
        execution_time = end_time - start_time
        
        self.locals['_stdout'] = stdout_content
        self.locals['_stderr'] = stderr_content
        
        return REPLResult(stdout_content, stderr_content, self.locals.copy(), execution_time)
    
    def get_cost_summary(self):
        raise NotImplementedError("Cost tracking is not implemented for the REPL Environment.")
