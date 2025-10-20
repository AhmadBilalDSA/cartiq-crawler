import os
import logging
import time
import random
from typing import Dict, Optional, Any
from llama_cpp import Llama
from bs4 import BeautifulSoup
import json
from pathlib import Path

logger = logging.getLogger(__name__)

class LLMParsingError(Exception):
    """Custom exception for LLM parsing errors"""
    pass

class LLMParseService:
    """Service for parsing web pages using LLM"""
    
    def __init__(self, model_path: Optional[str] = None):
        """
        Initialize the LLM parsing service.
        
        Args:
            model_path: Path to the GGUF model file. If None, will use environment variable.
        """
        self.model_path = model_path or os.getenv("LLM_MODEL_PATH")
        
        if not self.model_path:
            raise ValueError("LLM model path must be provided either as parameter or via LLM_MODEL_PATH environment variable")
        
        if not os.path.exists(self.model_path):
            raise FileNotFoundError(f"LLM model file not found at: {self.model_path}")
        
        # Initialize the LLM with instruct mode
        try:
            logger.info(f"Loading LLM model from: {self.model_path}")
            self.llm = Llama(
                model_path=self.model_path,
                n_ctx=2048,  # Context window
                n_threads=4,  # Number of CPU threads
                n_batch=512,  # Batch size
                use_mlock=True,  # Lock model in memory
                chat_format="llama-2",  # Use instruct mode
                verbose=False,  # Reduce verbose output
                seed=-1,  # Use random seed for non-deterministic responses
                logits_all=False,  # Don't cache logits
                embedding=False  # Disable embedding cache
            )
            logger.info("LLM model loaded successfully in instruct mode")
        except Exception as e:
            logger.error(f"Failed to load LLM model: {e}")
            raise LLMParsingError(f"Failed to load LLM model: {e}")
    
    def clean_html_content(self, html_content: str) -> str:
        """
        Clean HTML content to extract readable text.
        
        Args:
            html_content: Raw HTML content
            
        Returns:
            Cleaned text content
        """
        try:
            soup = BeautifulSoup(html_content, 'html.parser')
            
            # Remove script and style elements
            for script in soup(["script", "style"]):
                script.decompose()
            
            # Get text and normalize whitespace
            text = soup.get_text()
            lines = (line.strip() for line in text.splitlines())
            chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
            text = ' '.join(chunk for chunk in chunks if chunk)
            
            return text
        except Exception as e:
            logger.error(f"Error cleaning HTML content: {e}")
            return html_content
    
    def extract_product_info(self, html_content: str) -> Dict[str, Any]:
        """
        Extract product information from HTML content using LLM in instruct mode.
        
        Args:
            html_content: HTML content of the page
            
        Returns:
            Dictionary with extracted product information
        """
        try:
            # Clean the HTML content
            clean_text = self.clean_html_content(html_content)
            
            # Limit the text length to avoid exceeding context window
            max_length = 1500  # Adjust based on model context size
            if len(clean_text) > max_length:
                clean_text = clean_text[:max_length] + "..."
            
            # Create the instruct prompt for product information extraction
            messages = [
                {
                    "role": "system",
                    "content": "You are a product information extraction expert. Extract structured product data from web page content and return it as JSON. Be concise and accurate."
                },
                {
                    "role": "user", 
                    "content": f"Extract product information from this web page content. Return a JSON object with the following structure:\n{{\n  \"is_product_page\": boolean,\n  \"product\": {{\n    \"title\": string,\n    \"description\": string,\n    \"price\": number,\n    \"currency\": string,\n    \"availability\": string,\n    \"brand\": string,\n    \"category\": string,\n    \"images\": [string],\n    \"specifications\": {{\n      \"key\": \"value\"\n    }}\n  }}\n}}\n\nIf this is not a product page, set \"is_product_page\" to false and leave product as null.\n\nContent:\n{clean_text}"
                }
            ]
            
            # Generate response using LLM in instruct mode
            logger.info("Generating product information extraction using instruct mode")
            # Generate a truly random seed for each inference
            inference_seed = random.randint(1, 1000000) + int(time.time() * 1000) % 1000000
            response = self.llm.create_chat_completion(
                messages=messages,
                max_tokens=1024,
                temperature=0.7,  # Higher temperature for more variation
                top_p=0.9,
                repeat_penalty=1.2,
                seed=inference_seed,  # Dynamic random seed for each inference
                mirostat=0,  # Disable mirostat to prevent caching
                stream=False  # Ensure non-streaming for fresh responses
            )
            
            # Extract the response text
            response_text = response["choices"][0]["message"]["content"].strip()
            
            # Try to parse as JSON
            try:
                # Handle cases where the response might include markdown formatting
                if response_text.startswith("```json"):
                    response_text = response_text[7:]  # Remove ```json
                if response_text.startswith("```"):
                    response_text = response_text[3:]  # Remove ```
                if response_text.endswith("```"):
                    response_text = response_text[:-3]  # Remove ```
                
                result = json.loads(response_text)
                logger.info("Successfully extracted product information")
                return result
            except json.JSONDecodeError as e:
                logger.error(f"Failed to parse LLM response as JSON: {e}")
                logger.error(f"Response text: {response_text}")
                return {
                    "is_product_page": False,
                    "product": None,
                    "error": "Failed to parse LLM response"
                }
                
        except Exception as e:
            logger.error(f"Error extracting product information: {e}")
            raise LLMParsingError(f"Error extracting product information: {e}")
    
    def classify_page_type(self, html_content: str) -> Dict[str, Any]:
        """
        Classify the type of web page using LLM in instruct mode.
        
        Args:
            html_content: HTML content of the page
            
        Returns:
            Dictionary with page classification
        """
        try:
            # Clean the HTML content
            clean_text = self.clean_html_content(html_content)
            
            # Limit the text length
            max_length = 1000
            if len(clean_text) > max_length:
                clean_text = clean_text[:max_length] + "..."
            
            # Create the instruct prompt for page classification
            messages = [
                {
                    "role": "system",
                    "content": "You are a web page classifier. Analyze content and categorize it into one of these types: product, category, homepage, blog, or other. Be concise and provide confidence scores."
                },
                {
                    "role": "user",
                    "content": f"Classify the following web page content into one of these categories:\n- product: A product detail page\n- category: A category or listing page\n- homepage: The main homepage\n- blog: A blog or article page\n- other: Any other type of page\n\nReturn a JSON object with the following structure:\n{{\n  \"page_type\": \"product|category|homepage|blog|other\",\n  \"confidence\": number (0-100),\n  \"reasoning\": \"brief explanation\"\n}}\n\nContent:\n{clean_text}"
                }
            ]
            
            # Generate response using LLM in instruct mode
            logger.info("Classifying page type using instruct mode")
            # Generate a truly random seed for each inference
            inference_seed = random.randint(1, 1000000) + int(time.time() * 1000) % 1000000
            response = self.llm.create_chat_completion(
                messages=messages,
                max_tokens=256,
                temperature=0.7,  # Higher temperature for more variation
                top_p=0.9,
                repeat_penalty=1.2,
                seed=inference_seed,  # Dynamic random seed for each inference
                mirostat=0,  # Disable mirostat to prevent caching
                stream=False  # Ensure non-streaming for fresh responses
            )
            
            # Extract the response text
            response_text = response["choices"][0]["message"]["content"].strip()
            
            # Try to parse as JSON
            try:
                # Handle markdown formatting
                if response_text.startswith("```json"):
                    response_text = response_text[7:]
                if response_text.startswith("```"):
                    response_text = response_text[3:]
                if response_text.endswith("```"):
                    response_text = response_text[:-3]
                
                result = json.loads(response_text)
                logger.info(f"Successfully classified page as: {result.get('page_type', 'unknown')}")
                return result
            except json.JSONDecodeError as e:
                logger.error(f"Failed to parse LLM response as JSON: {e}")
                logger.error(f"Response text: {response_text}")
                return {
                    "page_type": "other",
                    "confidence": 0,
                    "reasoning": "Failed to parse LLM response",
                    "error": str(e)
                }
                
        except Exception as e:
            logger.error(f"Error classifying page type: {e}")
            raise LLMParsingError(f"Error classifying page type: {e}")
    
    def clear_cache(self):
        """Clear any internal LLM caches to ensure fresh responses."""
        try:
            # Reset the model's internal state if possible
            if hasattr(self.llm, 'reset'):
                self.llm.reset()
            # Clear context if available
            if hasattr(self.llm, 'clear'):
                self.llm.clear()
            logger.info("LLM cache cleared")
        except Exception as e:
            logger.warning(f"Could not clear LLM cache: {e}")

    def parse_with_llm(self, html_content: str, task: str = "product_info") -> Dict[str, Any]:
        """
        Parse HTML content using LLM based on the specified task.

        Args:
            html_content: HTML content to parse
            task: Type of parsing task ("product_info", "classify", etc.)

        Returns:
            Dictionary with parsing results
        """
        # Clear any potential cache before processing
        self.clear_cache()

        if task == "product_info":
            return self.extract_product_info(html_content)
        elif task == "classify":
            return self.classify_page_type(html_content)
        else:
            raise ValueError(f"Unknown parsing task: {task}")

# Global instance for reuse
_llm_service: Optional[LLMParseService] = None

def get_llm_service(force_refresh: bool = False) -> LLMParseService:
    """
    Get or create a global LLM parsing service instance.

    Args:
        force_refresh: If True, recreate the service instance to clear all caches

    Returns:
        LLMParseService instance
    """
    global _llm_service
    if _llm_service is None or force_refresh:
        _llm_service = LLMParseService()
        logger.info("LLM service instance created/refreshed")
    return _llm_service

def clear_llm_cache():
    """Clear the global LLM service cache."""
    global _llm_service
    if _llm_service:
        _llm_service.clear_cache()

def reset_llm_service():
    """Force reset the global LLM service instance."""
    global _llm_service
    _llm_service = None
    logger.info("LLM service instance reset")

def parse_page_with_llm(html_content: str, task: str = "product_info") -> Dict[str, Any]:
    """
    Parse a web page using the LLM service.
    
    Args:
        html_content: HTML content to parse
        task: Type of parsing task
        
    Returns:
        Dictionary with parsing results
    """
    try:
        service = get_llm_service()
        return service.parse_with_llm(html_content, task)
    except Exception as e:
        logger.error(f"Error parsing page with LLM: {e}")
        return {
            "error": str(e),
            "task": task
        }