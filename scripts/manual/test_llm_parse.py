#!/usr/bin/env python3
"""
Test script for LLM parsing service
"""

import sys
import os
import logging

# Add the app directory to the Python path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'app'))

from services.llm_parse import LLMParseService

def test_llm_parsing():
    """Test the LLM parsing service"""
    # Configure logging
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger(__name__)
    
    try:
        # Initialize the LLM parsing service
        # Note: You'll need to provide the path to your GGUF model file
        model_path = os.getenv("LLM_MODEL_PATH", "/app/models/tinyllama.gguf")
        
        logger.info(f"Testing LLM parsing service with model: {model_path}")
        
        # Initialize the service
        llm_service = LLMParseService(model_path=model_path)
        
        # Test HTML content
        test_html = """
        <html>
        <head><title>Test Product</title></head>
        <body>
            <h1>Test Product Title</h1>
            <p>This is a test product description.</p>
            <div class="price">$29.99</div>
            <div class="availability">In Stock</div>
        </body>
        </html>
        """
        
        # Test product information extraction
        logger.info("Testing product information extraction...")
        product_info = llm_service.extract_product_info(test_html)
        print("Product Information:")
        print(product_info)
        
        # Test page classification
        logger.info("Testing page classification...")
        classification = llm_service.classify_page_type(test_html)
        print("\nPage Classification:")
        print(classification)
        
        logger.info("LLM parsing service test completed successfully!")
        
    except Exception as e:
        logger.error(f"Error testing LLM parsing service: {e}")
        sys.exit(1)

if __name__ == "__main__":
    test_llm_parsing()