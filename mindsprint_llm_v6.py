import streamlit as st 
import os 
import git 
from pathlib import Path 
from dotenv import load_dotenv 
from docx import Document  
from reportlab.lib.pagesizes import letter 
from docx import Document  
import tempfile 
import tiktoken 
from concurrent.futures import ProcessPoolExecutor, as_completed 
import hashlib 
import ast 
import re 
import requests  # For calling the local Ollama LLM 

# Load environment variables from .env file 
load_dotenv() 

# Tokenizer for counting tokens 
tokenizer = tiktoken.get_encoding("cl100k_base") 
# Descriptions for each C4 model level 
c4_descriptions = { 
    "Context": "Shows the system and its environment, including all external systems and users.", 
    "Container": "Shows the high-level shape of the software architecture and how responsibilities are distributed.", 
    "Component": "Shows the internal structure of each container, including components and their interactions.", 
    "Code": "Shows the details of how a component is implemented, focusing on classes, functions, and their interactions." 
} 

# Function to count tokens in a given string 
def count_tokens(text: str) -> int: 
    return len(tokenizer.encode(text)) 
 
# Function to invoke the local LLM using Ollama 
def invoke_local_llm(prompt: str) -> str: 
    # Set up the API request to call the Ollama local LLM 

    api_url = "http://10.175.3.130/api/generate"  # Adjust this if needed
    headers = {"Content-Type": "application/json"}
    payload = {
        "model": "llama3.1:70b",  # Assuming Mistral is the model running in Ollama
        "prompt": prompt,
        "stream":False
    }
    response = requests.post(api_url, json=payload, headers=headers) 
    print("the response is :", response)
    if response.status_code == 200: 
        return response.json()["response"] 
    else: 
        raise Exception(f"Error invoking local LLM: {response.status_code} - {response.text}") 

# Function to clone the git repository securely into the provided temporary path 
def clone_git_repo_securely(repo_url: str, repo_path: str) -> None: 
    git.Repo.clone_from(repo_url, repo_path) 
    os.chmod(repo_path, 0o700) 

# Function to identify entry files in the repository 
def identify_entry_files(repo_path: str, user_provided_entry_file: str = None) -> list: 
    if user_provided_entry_file: 
        entry_file_path = Path(repo_path) / user_provided_entry_file 
        print(f"Checking for user provided entry file path :{entry_file_path}")
        if entry_file_path.is_file(): 
            print(f"User provided entry file found : {entry_file_path}")
            return [entry_file_path] 
        else: 
            print(f"User provided entry file {user_provided_entry_file} not found")
            st.warning(f"The specified entry file '{user_provided_entry_file}' was not found in the repository.") 

    entry_files = [] 
    possible_entry_filenames = ['main', 'index', 'app', 'start', 'run', 'server', 'Program'] 
    possible_extensions = ['.py', '.js', '.ts', '.java', '.cs','.cshtml', '.html', '.go', '.rb', '.aspx','.aspx.vb','.vb','.xml',''] 
 
    for filename in possible_entry_filenames:
        for extension in possible_extensions: 
            potential_entry = Path(repo_path) / f"{filename}{extension}" 
            if potential_entry.is_file(): 
                entry_files.append(potential_entry) 
     
    # Fallback to analyzing configuration files if no entry file is found 
    if not entry_files: 
        st.warning("No standard entry files detected. Attempting to analyze configuration files...") 
        config_entry = analyze_configuration_files(repo_path) 
        if config_entry: 
            entry_files.append(config_entry) 
     
    return entry_files 

# Function to analyze configuration files for potential entry points 
def analyze_configuration_files(repo_path: str) -> Path: 
    possible_config_files = ['package.json', 'Dockerfile', 'Makefile', 'pom.xml', 'build.gradle'] 
    for config_file in possible_config_files: 
        config_path = Path(repo_path) / config_file 
        if config_path.is_file(): 
            with open(config_path, 'r', encoding='utf-8', errors='ignore') as file: 
                content = file.read() 
                # For Node.js (package.json) 
                if config_file == 'package.json': 
                    match = re.search(r'"main":\s*"(.+?)"', content) 
                    if match: 
                        return Path(repo_path) / match.group(1) 
                    
                # For Dockerfile 
                elif config_file == 'Dockerfile': 
                    match = re.search(r'CMD\s+\[?"(.*?)"?\]', content) 
                    if match: 
                        return Path(repo_path) / match.group(1) 
    return None 

# Function to extract imports and dependencies from the entry files 
def extract_dependencies(entry_files: list) -> set: 
    dependencies = set() 
    for entry_file in entry_files: 
        print(f"Extracting dependencies from : {entry_file}")
        with open(entry_file, 'r', encoding='utf-8', errors='ignore') as file: 
            content = file.read() 
            # For Python

            if entry_file.suffix == '.py': 
                tree = ast.parse(content) 
                for node in ast.walk(tree): 
                    if isinstance(node, (ast.Import, ast.ImportFrom)): 
                        for alias in node.names: 
                            dependencies.add(alias.name.split('.')[0]) 
                    elif isinstance(node, ast.Call): 
                        if isinstance(node.func, ast.Name): 
                            dependencies.add(node.func.id) 

            # For JavaScript, TypeScript, etc. 
            elif entry_file.suffix in ['.js', '.ts']: 
                import_statements = re.findall(r'(import|require)\s+.*?["\'](.*?)["\']', content) 
                for _, imp in import_statements: 
                    dependencies.add(imp.split('/')[0]) 
            # For Java, C#, etc. 

             # For Java and C#  
            elif entry_file.suffix in ['.java', '.cs']:   
                # Extracting dependencies for Java  
                if entry_file.suffix == '.java':  
                    import_statements = re.findall(r'import\s+(.*?);', content)   
                    for imp in import_statements:   
                        dependencies.add(imp.split('.')[0])  
                # Extracting dependencies for C#  
                elif entry_file.suffix == '.cs':  
                    using_statements = re.findall(r'using\s+(.*?);', content)   
                    for us in using_statements:  
                        dependencies.add(us.split('.')[0]) 
    print(f"Extracted dependencies : {dependencies}")
    return dependencies 

# Function to identify relevant files based on entry point analysis and filter out hidden files and irrelevant extensions 
def identify_relevant_files(repo_path: str, dependencies: set) -> dict: 
    relevant_files = {} 
    excluded_dirs = ['venv', 'node_modules', 'dist', 'build', 'out', 'bin', 'obj', 'target',  
                     'coverage', '.cache', '__pycache__', '.next', '.angular', '.idea', '.vscode', 
                     '.git', '.svn', '.hg', '.cvs', '.bzr', 'tests', 'test', 'spec', 'examples', 'demo'] 
    excluded_extensions = ['.sample', '.pack', '.lock', '.log', '.md', '.txt', '.bak', '.swp',  
                           '.swo', '.tmp', '.old', '.jpg', '.png', '.gif', '.mp4', '.mp3',  
                           '.zip', '.tar.gz', '.csv', '.json', '.db', '.sqlite', '.pdf', '.docx', '.pptx'] 
 
    for path in Path(repo_path).rglob('*.*'): 
        if path.is_file() and not path.name.startswith('.') and not any(excluded_dir in path.parts for excluded_dir in excluded_dirs): 
            if path.suffix.lower() not in excluded_extensions: 
                with open(path, 'r', encoding='utf-8', errors='ignore') as file: 
                    content = file.read() 
                    # Check if the file contains any of the dependencies 
                    if any(dep in content for dep in dependencies): 
                        relevant_files[path.name] = content 
    return relevant_files 

# Function to chunk the code into smaller parts to avoid token limit exhaustion 
def chunk_code(code: str, max_chunk_size: int) -> list: 
    chunks = [] 
    for i in range(0, len(code), max_chunk_size): 
        chunks.append(code[i:i + max_chunk_size]) 
    return chunks 

# Function to process each file separately in parallel (with fallback for large files) 
def process_file(file_name: str, code: str, c4_level: str, cache_dir: str) -> tuple: 
    print("Processing file ", file_name)
    hash_key = hashlib.md5((file_name + c4_level).encode()).hexdigest() 
    cache_file_path = os.path.join(cache_dir, f"{hash_key}.txt") 

    if os.path.exists(cache_file_path): 
        st.write(f"Loading cached analysis for {file_name}...") 
        with open(cache_file_path, 'r', encoding='utf-8') as cache_file: 
            cached_summary = cache_file.read() 
            return cached_summary.split("\n### Mermaid Code\n")[0], cached_summary.split("\n### Mermaid Code\n")[1] 
    summary, mermaid_code = analyze_code_with_local_llm(file_name, code, c4_level) 
    with open(cache_file_path, 'w', encoding='utf-8') as cache_file: 
        cache_file.write(f"### Summary\n{summary}\n### Mermaid Code\n{mermaid_code}\n") 
    return summary, mermaid_code 

# Updated function to analyze the code with chunking and token limit handling using Ollama 
def analyze_code_with_local_llm(file_name: str, code: str, c4_level: str) -> tuple: 
    max_tokens = 32768 
    chunk_size = int(max_tokens * 0.5) 
    code_chunks = chunk_code(code, max_chunk_size=chunk_size) 
    combined_summary = ""
    combined_mermaid_code = "" 
    for i, chunk in enumerate(code_chunks): 
        st.write(f"Analyzing chunk {i+1}/{len(code_chunks)} of {file_name}...") 
        prompt = create_prompt(file_name, chunk, c4_level) 
        prompt_tokens = count_tokens(prompt) 
        chunk_tokens = count_tokens(chunk) 
        
        if prompt_tokens + chunk_tokens > max_tokens: 
            st.error(f"Chunk {i+1} exceeds the token limit after combining with the prompt. Skipping...") 
            continue 
 
        # Call the local LLM via Ollama API 
        result = invoke_local_llm(prompt) 

        # Extract the summary and Mermaid code from the response 
        summary = result.split("```mermaid")[0].strip() 
        mermaid_code = "" 
        if "```mermaid" in result: 
            mermaid_code = result.split("```mermaid")[1].strip() 
            if "```" in mermaid_code: 
                mermaid_code = mermaid_code.split("```")[0].strip()
 
        combined_summary += summary + "\n" 
        combined_mermaid_code += mermaid_code + "\n" 
        print(" Summary is ",combined_summary)
        
    return combined_summary, combined_mermaid_code 

# Function to create the appropriate prompt based on the selected C4 level 
def create_prompt(file_name: str, code: str, c4_level: str) -> str: 
    if c4_level == "Context": 
        return ( 
            f"Analyze the following code file to generate a System Context level understanding and corresponding Mermaid diagram according to the C4 model:\n\n" 
            f"File: {file_name}\n\n{code}\n\n" 
            f"Strict accuracy and completeness are required: the analysis and mermaid diagram must accurately and using correct syntax reflect the content and logic found in the provided code files, " 
            f"including all relevant functions, their interconnections, and interactions with external systems and users. " 
            f"The analysis should provide a detailed and comprehensive summary, and generate a System Context diagram that shows the system as a box in the center, surrounded by its users and other systems it interacts with. " 
            f"Detail isn't important here as this is your zoomed-out view showing the big picture. Focus on people (actors, roles, personas) and software systems rather than technologies or low-level details. " 
            f"Avoid over-simplification, and ensure that all critical components and connections are represented." 
        ) 
    elif c4_level == "Container": 
        return ( 
            f"Analyze the following code file to generate a Container level understanding and corresponding Mermaid diagram according to the C4 model:\n\n" 
            f"File: {file_name}\n\n{code}\n\n" 
            f"Strict accuracy and completeness are required: the analysis and mermaid diagram must accurately and using correct syntax reflect the content and logic found in the provided code files, " 
            f"including all relevant functions, their interconnections, and how responsibilities are distributed across containers. " 
            f"The analysis should provide a detailed and comprehensive summary, and generate a Container diagram that shows the high-level shape of the software architecture, including major technology choices and container communication. " 
            f"Zoom in to the system boundary with a focus on containers like web applications, databases, or microservices, showing how they communicate with each other. Avoid over-simplification, and ensure that all critical components and connections are represented." 
        ) 
    elif c4_level == "Component": 
        return ( 
            f"Analyze the following code file to generate a Component level understanding and corresponding Mermaid diagram according to the C4 model:\n\n" 
            f"File: {file_name}\n\n{code}\n\n" 
            f"Strict accuracy and completeness are required: the analysis and mermaid diagram must accurately and using correct syntax reflect the content and logic found in the provided code files, " 
            f"including all relevant functions, their interconnections, and interactions within the container. " 
            f"The analysis should provide a detailed and comprehensive summary, and generate a Component diagram that shows the internal structure of the container, including major components and their interactions. " 
            f"Decompose each container to identify the main components, their responsibilities, and how they work together. Avoid over-simplification, and ensure that all critical components and connections are represented." 
        ) 
    elif c4_level == "Code": 
        return ( 
            f"Analyze the following code file to generate a Code level understanding and corresponding Mermaid diagram according to the C4 model:\n\n" 
            f"File: {file_name}\n\n{code}\n\n" 
            f"Strict accuracy and completeness are required: the analysis and mermaid diagram must accurately and using correct syntax reflect the content and logic found in the provided code files, " 
            f"including all relevant classes, functions, and their interconnections. " 
            f"The analysis should provide a detailed and comprehensive summary and generate a Code diagram that shows the detailed structure of the code, including classes, functions, and their interactions within the component. " 
            f"Describe how these code elements work together to implement the component's functionality. Avoid over-simplification, and ensure that all critical components and connections are represented." 
        ) 

# Function to save the analysis report and Mermaid code to a dynamically named .txt file 
def save_analysis_to_file(file_name: str, c4_level: str, summary: str, mermaid_code: str, output_dir: str) -> str: 
    safe_file_name = f"{file_name}_{c4_level}_analysis.txt".replace("/", "_").replace("\\", "_") 
    file_path = os.path.join(output_dir, safe_file_name) 
    with open(file_path, 'w', encoding='utf-8') as file: 
        file.write("### Summary\n") 
        file.write(summary + "\n\n") 
        file.write("### Mermaid Code\n") 
        file.write("```mermaid\n") 
        file.write(mermaid_code + "\n") 
        file.write("```") 
    return file_path 

# Function to handle batch processing of files and generate combined summary 
def generate_combined_summary_from_batches(batch_summaries: list, c4_level: str) -> tuple: 
    #(change)
    #combined_analysis = "\n".join([summary for summary in batch_summaries if "```mermaid" not in summary]) 
    #combined_analysis =  ", ".join([summary for summary in batch_summaries if "```mermaid" not in summary]) 
    #", ".join(batch_summaries)  
    combined_analysis =  ", ".join(batch_summaries) #try to execute this once
    print("Combined Analysis is :", combined_analysis)

    # Create the appropriate prompt for the combined summary 
    prompt = create_combined_prompt(combined_analysis, c4_level) 
     
    # Send the prompt to the local LLM for generating the combined summary and Mermaid code 
    result = invoke_local_llm(prompt) 
     
    # Extract the summary and Mermaid code from the response 
    summary = result.split("```mermaid")[0].strip() 
    mermaid_code = "" 
    if "```mermaid" in result: 
        mermaid_code = result.split("```mermaid")[1].strip() 
        if "```" in mermaid_code: 
            mermaid_code = mermaid_code.split("```")[0].strip()      
    return summary, mermaid_code 

#final_combined_result=None

def generate_overall_summary_from_batches(batch_summaries: list, c4_level: str) -> tuple:   
     # If there are no batch summaries provided, return empty results  
    if not batch_summaries:  
        return "", ""  # Ensure both return values are empty strings  

    # Combine all summaries into a single string  
    combined_analysis = ", ".join(batch_summaries)  
    print("Combined Analysis is:", combined_analysis)  

    # Determine a suitable chunk size for the prompt  
    max_tokens = 32768  
    chunk_size = int(max_tokens * 0.5)  # Adjust chunk size to a manageable size for LLM  

    # Chunk the combined analysis for processing  
    combined_analysis_chunks = chunk_code(combined_analysis, max_chunk_size=chunk_size)  
    final_combined_summary = ""  
    final_combined_mermaid_code = ""  

    for i, chunk in enumerate(combined_analysis_chunks):  
        print(f"Generating final summary for analysis chunk {i + 1}/{len(combined_analysis_chunks)}...")  
        
        # Create the prompt for this chunk of combined analysis  
        prompt = create_combined_prompt(chunk, c4_level)  
        
        # Send the prompt to the local LLM for generating the combined summary and Mermaid code   
        result = invoke_local_llm(prompt)   
        
        # Extract the summary and Mermaid code from the response   
        summary = result.split("```mermaid")[0].strip()   
        mermaid_code = ""   
        if "```mermaid" in result:   
            mermaid_code = result.split("```mermaid")[1].strip()   
            if "```" in mermaid_code:   
                mermaid_code = mermaid_code.split("```")[0].strip()   
        
        final_combined_summary += summary + "\n"  
        prompt_new = create_combined_prompt(final_combined_summary, c4_level)  
        
        # Send the prompt to the local LLM for generating the combined summary and Mermaid code   
        final_combined_result = invoke_local_llm(prompt_new)
        
        final_combined_mermaid_code += mermaid_code + "\n"

    # Final safety to ensure that final_combined_result is defined  
    final_combined_result = final_combined_result.strip() if 'final_combined_result' in locals() else ""  
    
    return final_combined_result.strip(), final_combined_mermaid_code.strip()


# Function to create the appropriate prompt for the combined summary and Mermaid code 
def create_combined_prompt(combined_analysis: str, c4_level: str) -> str: 
    if c4_level == "Context": 
        return ( 
            f"Based on the following detailed analyses of all relevant files, generate a single comprehensive System Context level summary and corresponding Mermaid diagram according to the C4 model:\n\n" 
            f"{combined_analysis}\n\n" 
            f"Based on the following detailed analyses of all relevant files, Include a one liner that says what the whole application is doing,what it is connected with and what are its functionalities:\n\n" 
            f"Focus on the system's overall structure and its interactions with external entities, ensuring that the summary provides a holistic view of the entire application across all files, without focusing on any single file. " 
            f"Strict accuracy and completeness are required: the analysis and mermaid diagram must accurately and using correct syntax reflect the content and logic found in all provided code files, " 
            f"including all relevant functions, their interconnections, and interactions with external systems and users. " 
            f"The analysis should provide a detailed and comprehensive summary and generate a System Context diagram that shows the system as a box in the center, surrounded by its users and other systems it interacts with. " 
            f"Detail isn't important here as this is your zoomed-out view showing the big picture. Avoid over-simplification, and ensure that all critical components and connections are represented." 
        ) 
    elif c4_level == "Container": 
        return ( 
            f"Based on the following detailed analyses of all relevant files, generate a single comprehensive Container level summary and corresponding Mermaid diagram according to the C4 model:\n\n" 
            f"{combined_analysis}\n\n" 
            f"Based on the following detailed analyses of all relevant files, Include a one liner that says what the whole application is doing,what it is connected with and what are its functionalities:\n\n" 
            f"Focus on how responsibilities are distributed across containers, ensuring that the summary provides a holistic view of the entire application across all files, without focusing on any single file. " 
            f"Strict accuracy and completeness are required: the analysis and mermaid diagram must accurately and using correct syntax reflect the content and logic found in all provided code files, " 
            f"including all relevant functions, their interconnections, and how responsibilities are distributed across containers. " 
            f"The analysis should provide a detailed and comprehensive summary and generate a Container diagram that shows the high-level shape of the software architecture, including major technology choices and container communication. " 
            f"Zoom in to the system boundary with a focus on containers like web applications, databases, or microservices, showing how they communicate with each other. Avoid over-simplification, and ensure that all critical components and connections are represented." 
        ) 
    elif c4_level == "Component": 
        return ( 
            f"Based on the following detailed analyses of all relevant files, generate a single comprehensive Component level summary and corresponding Mermaid diagram according to the C4 model:\n\n" 
            f"{combined_analysis}\n\n" 
            f"Based on the following detailed analyses of all relevant files, Include a one liner that says what the whole application is doing,what it is connected with and what are its functionalities:\n\n" 
            f"Focus on how components within the containers interact, ensuring that the summary provides a holistic view of the entire application across all files, without focusing on any single file. " 
            f"Strict accuracy and completeness are required: the analysis and mermaid diagram must accurately and using correct syntax reflect the content and logic found in all provided code files, " 
            f"including all relevant functions, their interconnections, and interactions within the container. " 
            f"The analysis should provide a detailed and comprehensive summary and generate a Component diagram that shows the internal structure of the container, including major components and their interactions. " 
            f"Decompose each container to identify the main components, their responsibilities, and how they work together. Avoid over-simplification, and ensure that all critical components and connections are represented." 
        ) 
    elif c4_level == "Code": 
        return ( 
            f"Based on the following detailed analyses of all relevant files, generate a single comprehensive Code level summary and corresponding Mermaid diagram according to the C4 model:\n\n" 
            f"{combined_analysis}\n\n" 
            f"Based on the following detailed analyses of all relevant files, Include a one liner that says what the whole application is doing,what it is connected with and what are its functionalities:\n\n" 
            f"Focus on the detailed structure of the code, including classes, functions, and their interactions within the component. " 
            f"Ensure that the summary provides a holistic view of the entire application across all files, without focusing on any single file. " 
            f"Strict accuracy and completeness are required: the analysis and mermaid diagram must accurately and using correct syntax reflect the content and logic found in all provided code files, " 
            f"including all relevant classes, functions, and their interconnections. " 
            f"The analysis should provide a detailed and comprehensive summary and generate a Code diagram that shows the detailed structure of the code, including classes, functions, and their interactions within the component. " 
            f"Describe how these code elements work together to implement the component's functionality. Avoid over-simplification, and ensure that all critical components and connections are represented." 
        ) 
 
def add_bold_text(paragraph, text):  
    run = paragraph.add_run(text)  
    run.bold = True  
 
def parse_markdown_content(doc, content):  
    # Split content by lines for processing  
    for line in content.split("\n"):  
        if line.startswith("# "):  # Level 1 Heading  
            doc.add_heading(line.replace("# ", "").strip(), level=1)  
        elif line.startswith("## "):  # Level 2 Heading  
            doc.add_heading(line.replace("## ", "").strip(), level=2)  
        elif line.startswith("### "):  # Level 3 Heading  
            doc.add_heading(line.replace("### ", "").strip(), level=3)  
        elif line.startswith("- "):  # Bullet points  
            paragraph = doc.add_paragraph()  
            add_bold_text(paragraph, line.replace("- ", "").strip())  
        elif line.startswith("1. "):  # Numbered list items  
            paragraph = doc.add_paragraph()  
            add_bold_text(paragraph, line.replace("1. ", "").strip())  
        elif "|" in line:  # Table detection  
            cells = [cell.strip() for cell in line.split("|")[1:-1]]  
            if len(cells) > 1:  
                if not hasattr(doc, 'table'):  
                    table = doc.add_table(rows=1, cols=len(cells))  
                    hdr_cells = table.rows[0].cells  
                    for i, header in enumerate(cells):  
                        hdr_cells[i].text = header  
                    doc.table = table  # Mark table as created  
                else:  
                    row_cells = doc.table.add_row().cells  
                    for i, cell in enumerate(cells):  
                        row_cells[i].text = cell  
        else:  
            # Check for bold text enclosed in ** and remove them  
            if '**' in line:  
                text = line.replace('**', '').strip()  # Remove the asterisks  
                paragraph = doc.add_paragraph()  
                add_bold_text(paragraph, text)  # Add bold text  
            else:  
                paragraph = doc.add_paragraph()  
                paragraph.add_run(line.strip())  # For regular paragraphs  
 
def save_to_docx_summary(output_dir, file_name, summary, mermaid_code, c4_level):  
    doc = Document()  
 
    # Set the title of the document  
    doc.add_heading(f'Analysis for {file_name} ({c4_level} Level)', level=1)  
 
    # Add Summary  
    doc.add_heading('Summary', level=2)  
    parse_markdown_content(doc, summary)  # Use the new parsing function for summary  
 
    # Optionally Add Mermaid Code (if needed)  
    doc.add_heading('Mermaid Code', level=2)  
    #add heading to check mermaid syntax

    mermaid_paragraph = doc.add_paragraph()  
    run = mermaid_paragraph.add_run(mermaid_code)  # Add the mermaid code text to a run  
    run.font.name = 'Times New Roman'  # Set the font name to Times New Roman  
    #run.font.size = Pt(12)  # Set the font size to 12  
 
    # Save the document  
    doc_file_path = os.path.join(output_dir, f"{file_name}.docx")  
    doc.save(doc_file_path)  

# Function to generate a detailed report for the repository or local folder 
def generate_repo_analysis_report(repo_url: str, local_folder_path: str, c4_level: str, user_provided_entry_file: str = None) -> None:   
    cache_dir = os.path.join(tempfile.gettempdir(), "repo_analysis_cache")   
    if not os.path.exists(cache_dir):   
        os.makedirs(cache_dir)   

    if repo_url:   
        # Extract repository name from the repo URL  
        repo_name = repo_url.split('/')[-1].replace('.git', '')  # Assuming it's a git URL  
        # Use a temporary directory to store the cloned repo securely   
        with tempfile.TemporaryDirectory() as repo_path:   
            clone_git_repo_securely(repo_url, repo_path)   
            entry_files = identify_entry_files(repo_path, user_provided_entry_file)   
            dependencies = extract_dependencies(entry_files)   
            relevant_files = identify_relevant_files(repo_path, dependencies)   
    elif local_folder_path:   
        # Use the local folder path provided  
        repo_name = os.path.basename(local_folder_path)  # Get the folder name  
        entry_files = identify_entry_files(local_folder_path, user_provided_entry_file)   
        dependencies = extract_dependencies(entry_files)   
        relevant_files = identify_relevant_files(local_folder_path, dependencies)   
    else:   
        st.error("Please provide either a Git repository URL or a local folder path.")   
        return   

    output_dir_eachfile = tempfile.mkdtemp()   
    output_dir = os.getcwd()         

    # Ensure there is a "documents" folder  
    documents_folder = os.path.join(output_dir, "documents")  
    os.makedirs(documents_folder, exist_ok=True)  

    # Create a temporary directory to save analysis files   
    batch_summaries = []   
    with ProcessPoolExecutor() as executor:   
        print("Processing files in parallel.......")
        futures = {   
            executor.submit(process_file, file_name, code, c4_level, cache_dir): file_name   
            for file_name, code in relevant_files.items()   
        }   
        for future in as_completed(futures):   
            file_name = futures[future]   
            try:   
                summary, mermaid_code = future.result()   
                print(f"Successfully processed file : {file_name}")
                save_analysis_to_file(file_name, c4_level, summary, mermaid_code, output_dir_eachfile)   
                batch_summaries.append(summary)  # Only appending summary, not Mermaid code (change)  
                
                # Display individual file analysis   
                st.subheader(f"Analysis for {file_name} ({c4_level} Level)")   
                st.write("### Summary")   
                st.code(summary, language="markdown")   
                st.write("### Mermaid Code")   
                st.code(f"```mermaid\n{mermaid_code}\n```", language="markdown")   
                st.write("=" * 80)   
            except Exception as e:   
                print(f"Error processing {file_name}: {e}")
                st.error(f"Error processing {file_name}: {e}")   
    batch_summaries_generate = ", ".join(batch_summaries)  
    print(f"Generated batch summaries : {batch_summaries_generate}")
    print("Batch summary generated : ", type(batch_summaries_generate))  

    # Generate the combined summary and overall analysis from batch summaries   
    st.write("Generating combined application summary and overall analysis...")   
    combined_summary, combined_mermaid_code = generate_combined_summary_from_batches(batch_summaries, c4_level)  
    overall_summary, overall_mermaid_code = generate_overall_summary_from_batches(batch_summaries, c4_level)  

    # Display the combined analysis and overall summary in the Streamlit app   
    st.subheader(f"Combined Application Summary and Diagram ({c4_level} Level)")   
    st.write("### Summary")   
    st.code(overall_summary, language="markdown")   
    st.write("### Mermaid Code")   
    st.code(f"```mermaid\n{overall_mermaid_code}\n```", language="markdown")   

    # Save combined summary to DOCX and PDF  
    final_summary = batch_summaries_generate + combined_summary  
    
    # Construct the filenames   
    overall_summary_filename = f"{repo_name}_{c4_level}_overall_summary"  
    combined_summary_filename = f"{repo_name}_{c4_level}_combined_summary"  

    # Save to the documents folder  
    save_to_docx_summary(documents_folder, overall_summary_filename, overall_summary, overall_mermaid_code, c4_level)  
    save_to_docx_summary(documents_folder, combined_summary_filename, final_summary, combined_mermaid_code, c4_level)  
    
    # Clean up cache directory after processing   
    # shutil.rmtree(cache_dir)  

# Streamlit App UI Enhancements 
st.title("CATS (Code Analysis and Tracing Service)") 
st.subheader("Analyze your codebase and generate diagrams") 

# Input options for the user 
repo_url = st.text_input("Enter the Git repository URL (leave blank if using a local folder):") 
local_folder_path = st.text_input("Enter the path to the local folder (leave blank if using a Git repository):") 
user_provided_entry_file = st.text_input("Specify the entry file name (optional):") 

# Dropdown for selecting the C4 model level 
c4_level = st.selectbox( 
    "Select the C4 Model Level:", 
    ["Context", "Container", "Component", "Code"] 
) 

# Show the description of the selected C4 model level 
st.write(f"**Description:** {c4_descriptions[c4_level]}") 

if st.button("Analyze"): 
    with st.spinner("Cloning and analyzing the repository or local folder..."): 
        generate_repo_analysis_report(repo_url, local_folder_path, c4_level, user_provided_entry_file) 
    st.success("Analysis complete!") 
    print("Analysis Complete")
