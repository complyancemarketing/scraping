import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
import json
import hashlib
import time
import os
from datetime import datetime
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
import pickle
from collections import defaultdict
import difflib
import xml.etree.ElementTree as ET

class WebsiteScraper:
    def __init__(self, base_url, max_depth=3, delay=1, use_selenium=True):
        self.base_url = base_url
        self.domain = urlparse(base_url).netloc
        self.max_depth = max_depth
        self.delay = delay
        self.use_selenium = use_selenium
        self.visited_urls = set()
        self.scraped_data = {}
        self.previous_data = {}
        self.changes = []
        self.sitemap_urls = set()
        
        # Setup directories
        os.makedirs('scraped_data', exist_ok=True)
        os.makedirs('changes', exist_ok=True)
        
        # Setup Selenium if needed
        if self.use_selenium:
            self.setup_selenium()
    
    def setup_selenium(self):
        """Setup Selenium WebDriver with Chrome"""
        chrome_options = Options()
        chrome_options.add_argument('--headless')  # Run in background
        chrome_options.add_argument('--no-sandbox')
        chrome_options.add_argument('--disable-dev-shm-usage')
        chrome_options.add_argument('--disable-gpu')
        chrome_options.add_argument('--window-size=1920,1080')
        
        try:
            self.driver = webdriver.Chrome(options=chrome_options)
            self.driver.set_page_load_timeout(60)  # Increased timeout
        except Exception as e:
            print(f"Error setting up Selenium: {e}")
            print("Falling back to requests-only mode")
            self.use_selenium = False
    
    def find_sitemaps(self):
        """Find and parse sitemap URLs"""
        sitemap_urls = []
        
        # Common sitemap locations
        common_paths = [
            '/sitemap.xml',
            '/sitemap_index.xml', 
            '/sitemaps.xml',
            '/sitemap.txt',
            '/robots.txt'
        ]
        
        base_domain = f"{urlparse(self.base_url).scheme}://{self.domain}"
        
        for path in common_paths:
            sitemap_url = base_domain + path
            try:
                headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
                response = requests.get(sitemap_url, headers=headers, timeout=10)
                
                if response.status_code == 200:
                    if path == '/robots.txt':
                        # Parse robots.txt for sitemap references
                        for line in response.text.split('\n'):
                            if line.lower().startswith('sitemap:'):
                                sitemap_urls.append(line.split(':', 1)[1].strip())
                    else:
                        sitemap_urls.append(sitemap_url)
                        print(f"Found sitemap: {sitemap_url}")
                        
            except Exception as e:
                continue
        
        return sitemap_urls
    
    def parse_sitemap(self, sitemap_url):
        """Parse sitemap XML and extract URLs"""
        urls = set()
        
        try:
            headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
            response = requests.get(sitemap_url, headers=headers, timeout=15)
            response.raise_for_status()
            
            # Handle both XML and text sitemaps
            if sitemap_url.endswith('.txt'):
                # Plain text sitemap
                for line in response.text.strip().split('\n'):
                    url = line.strip()
                    if url and self.is_same_domain(url):
                        urls.add(self.clean_url(url))
            else:
                # XML sitemap
                try:
                    root = ET.fromstring(response.content)
                    
                    # Handle sitemap index files
                    for sitemap in root.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}sitemap'):
                        loc = sitemap.find('{http://www.sitemaps.org/schemas/sitemap/0.9}loc')
                        if loc is not None:
                            # Recursively parse nested sitemaps
                            nested_urls = self.parse_sitemap(loc.text)
                            urls.update(nested_urls)
                    
                    # Handle regular sitemap files
                    for url_elem in root.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}url'):
                        loc = url_elem.find('{http://www.sitemaps.org/schemas/sitemap/0.9}loc')
                        if loc is not None and self.is_same_domain(loc.text):
                            urls.add(self.clean_url(loc.text))
                            
                except ET.ParseError:
                    # Try parsing as HTML with sitemap links
                    soup = BeautifulSoup(response.content, 'html.parser')
                    for link in soup.find_all('a', href=True):
                        url = urljoin(sitemap_url, link['href'])
                        if self.is_same_domain(url):
                            urls.add(self.clean_url(url))
                            
        except Exception as e:
            print(f"Error parsing sitemap {sitemap_url}: {e}")
        
        return urls
    
    def discover_urls_from_sitemaps(self):
        """Discover all URLs from sitemaps"""
        print("Discovering URLs from sitemaps...")
        
        sitemaps = self.find_sitemaps()
        
        for sitemap_url in sitemaps:
            urls = self.parse_sitemap(sitemap_url)
            self.sitemap_urls.update(urls)
            print(f"Found {len(urls)} URLs in {sitemap_url}")
        
        print(f"Total URLs discovered from sitemaps: {len(self.sitemap_urls)}")
        return self.sitemap_urls
    
    def is_same_domain(self, url):
        """Check if URL belongs to the same domain"""
        return urlparse(url).netloc == self.domain
    
    def clean_url(self, url):
        """Clean and normalize URL"""
        # Remove fragments and query parameters for deduplication
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    
    def extract_links_selenium(self, url):
        """Extract all links from a page using Selenium"""
        links = set()
        try:
            self.driver.get(url)
            WebDriverWait(self.driver, 30).until(  # Increased wait time
                EC.presence_of_element_located((By.TAG_NAME, "body"))
            )
            
            # Find all clickable elements
            clickable_elements = self.driver.find_elements(By.XPATH, 
                "//a[@href] | //button[@onclick] | //div[@onclick] | //span[@onclick]")
            
            for element in clickable_elements:
                try:
                    # Get href attribute
                    href = element.get_attribute('href')
                    if href:
                        full_url = urljoin(url, href)
                        if self.is_same_domain(full_url):
                            links.add(self.clean_url(full_url))
                    
                    # Try clicking interactive elements to reveal dynamic content
                    onclick = element.get_attribute('onclick')
                    if onclick and 'javascript:' not in onclick.lower():
                        try:
                            self.driver.execute_script("arguments[0].click();", element)
                            time.sleep(0.5)  # Wait for dynamic content
                            
                            # Check for new links after click
                            new_links = self.driver.find_elements(By.XPATH, "//a[@href]")
                            for new_link in new_links:
                                new_href = new_link.get_attribute('href')
                                if new_href:
                                    full_url = urljoin(url, new_href)
                                    if self.is_same_domain(full_url):
                                        links.add(self.clean_url(full_url))
                        except:
                            continue
                            
                except Exception as e:
                    continue
                    
        except Exception as e:
            print(f"Error extracting links from {url}: {e}")
        
        return links
    
    def extract_content_selenium(self, url):
        """Extract all content from a page using Selenium"""
        content = {
            'url': url,
            'timestamp': datetime.now().isoformat(),
            'title': '',
            'text_content': '',
            'forms': [],
            'tables': [],
            'metadata': {}
        }
        
        try:
            self.driver.get(url)
            WebDriverWait(self.driver, 30).until(  # Increased wait time
                EC.presence_of_element_located((By.TAG_NAME, "body"))
            )
            
            # Extract title
            try:
                content['title'] = self.driver.title
            except:
                pass
            
            # Extract all text content
            try:
                body = self.driver.find_element(By.TAG_NAME, "body")
                content['text_content'] = body.text
            except:
                pass
            
            # Extract forms
            try:
                forms = self.driver.find_elements(By.TAG_NAME, "form")
                for form in forms:
                    inputs = form.find_elements(By.XPATH, ".//input | .//textarea | .//select")
                    form_data = {
                        'action': form.get_attribute('action') or '',
                        'method': form.get_attribute('method') or 'get',
                        'inputs': []
                    }
                    for inp in inputs:
                        form_data['inputs'].append({
                            'type': inp.get_attribute('type') or 'text',
                            'name': inp.get_attribute('name') or '',
                            'placeholder': inp.get_attribute('placeholder') or ''
                        })
                    content['forms'].append(form_data)
            except:
                pass
            
            # Extract tables
            try:
                tables = self.driver.find_elements(By.TAG_NAME, "table")
                for table in tables:
                    rows = table.find_elements(By.TAG_NAME, "tr")
                    table_data = []
                    for row in rows:
                        cells = row.find_elements(By.XPATH, ".//td | .//th")
                        row_data = [cell.text for cell in cells]
                        if row_data:
                            table_data.append(row_data)
                    if table_data:
                        content['tables'].append(table_data)
            except:
                pass
            
            # Extract metadata
            try:
                meta_tags = self.driver.find_elements(By.TAG_NAME, "meta")
                for meta in meta_tags:
                    name = meta.get_attribute('name') or meta.get_attribute('property')
                    content_attr = meta.get_attribute('content')
                    if name and content_attr:
                        content['metadata'][name] = content_attr
            except:
                pass
                
        except Exception as e:
            print(f"Error extracting content from {url}: {e}")
        
        return content
    
    def extract_content_requests(self, url):
        """Extract content using requests and BeautifulSoup (fallback)"""
        content = {
            'url': url,
            'timestamp': datetime.now().isoformat(),
            'title': '',
            'text_content': '',
            'forms': [],
            'tables': [],
            'metadata': {}
        }
        
        try:
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }
            response = requests.get(url, headers=headers, timeout=30)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.content, 'html.parser')
            
            # Extract title
            title_tag = soup.find('title')
            if title_tag:
                content['title'] = title_tag.get_text().strip()
            
            # Extract all text
            content['text_content'] = soup.get_text(separator=' ', strip=True)
            
            # Extract forms
            for form in soup.find_all('form'):
                inputs = form.find_all(['input', 'textarea', 'select'])
                form_data = {
                    'action': form.get('action', ''),
                    'method': form.get('method', 'get'),
                    'inputs': []
                }
                for inp in inputs:
                    form_data['inputs'].append({
                        'type': inp.get('type', 'text'),
                        'name': inp.get('name', ''),
                        'placeholder': inp.get('placeholder', '')
                    })
                content['forms'].append(form_data)
            
            # Extract tables
            for table in soup.find_all('table'):
                rows = table.find_all('tr')
                table_data = []
                for row in rows:
                    cells = row.find_all(['td', 'th'])
                    row_data = [cell.get_text(strip=True) for cell in cells]
                    if row_data:
                        table_data.append(row_data)
                if table_data:
                    content['tables'].append(table_data)
            
            # Extract metadata
            for meta in soup.find_all('meta'):
                name = meta.get('name') or meta.get('property')
                content_attr = meta.get('content')
                if name and content_attr:
                    content['metadata'][name] = content_attr
                    
        except Exception as e:
            print(f"Error extracting content from {url}: {e}")
        
        return content
    
    def crawl_website(self, start_url=None, depth=0):
        """Recursively crawl the website"""
        if start_url is None:
            start_url = self.base_url
        
        # First, discover URLs from sitemaps
        if depth == 0:  # Only do this once at the beginning
            sitemap_urls = self.discover_urls_from_sitemaps()
            
            # Add sitemap URLs to crawling queue
            print(f"Adding {len(sitemap_urls)} URLs from sitemaps to crawling queue")
            for url in sitemap_urls:
                if url not in self.visited_urls:
                    self.crawl_single_page(url)
        
        if depth > self.max_depth or start_url in self.visited_urls:
            return
        
        print(f"Crawling: {start_url} (depth: {depth})")
        self.visited_urls.add(start_url)
        
        # Extract content
        if self.use_selenium:
            content = self.extract_content_selenium(start_url)
            links = self.extract_links_selenium(start_url)
        else:
            content = self.extract_content_requests(start_url)
            # Extract links using BeautifulSoup
            try:
                response = requests.get(start_url, timeout=30)
                soup = BeautifulSoup(response.content, 'html.parser')
                links = set()
                for a in soup.find_all('a', href=True):
                    full_url = urljoin(start_url, a['href'])
                    if self.is_same_domain(full_url):
                        links.add(self.clean_url(full_url))
            except:
                links = set()
        
        # Store content
        url_hash = hashlib.md5(start_url.encode()).hexdigest()
        self.scraped_data[url_hash] = content
        
        # Continue crawling discovered links
        for link in links:
            if link not in self.visited_urls and link not in self.sitemap_urls:
                time.sleep(self.delay)  # Be respectful
                self.crawl_website(link, depth + 1)
    
    def crawl_single_page(self, url):
        """Crawl a single page without following links"""
        if url in self.visited_urls:
            return
            
        print(f"Scraping: {url}")
        self.visited_urls.add(url)
        
        # Extract content
        if self.use_selenium:
            content = self.extract_content_selenium(url)
        else:
            content = self.extract_content_requests(url)
        
        # Store content
        url_hash = hashlib.md5(url.encode()).hexdigest()
        self.scraped_data[url_hash] = content
        
        time.sleep(self.delay)  # Be respectful
    
    def save_data(self, filename=None):
        """Save scraped data to file"""
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"scraped_data/data_{timestamp}.json"
        
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(self.scraped_data, f, indent=2, ensure_ascii=False)
        
        print(f"Data saved to {filename}")
        return filename
    
    def save_data_as_text(self, filename=None):
        """Save scraped data to a readable text file"""
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"scraped_data/scraped_data_{timestamp}.txt"
        
        with open(filename, 'w', encoding='utf-8') as f:
            f.write(f"WEBSITE SCRAPING RESULTS\n")
            f.write(f"Base URL: {self.base_url}\n")
            f.write(f"Scraping Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"Total Pages Scraped: {len(self.scraped_data)}\n")
            f.write("=" * 80 + "\n\n")
            
            for i, (url_hash, content) in enumerate(self.scraped_data.items(), 1):
                f.write(f"PAGE {i}\n")
                f.write(f"URL: {content['url']}\n")
                f.write(f"Timestamp: {content['timestamp']}\n")
                f.write("-" * 50 + "\n")
                
                # Title
                if content['title']:
                    f.write(f"TITLE: {content['title']}\n\n")
                
                # Text content
                if content['text_content']:
                    f.write("CONTENT:\n")
                    f.write(content['text_content'])
                    f.write("\n\n")
                
                # Forms
                if content['forms']:
                    f.write("FORMS FOUND:\n")
                    for j, form in enumerate(content['forms'], 1):
                        f.write(f"  Form {j}:\n")
                        f.write(f"    Action: {form['action']}\n")
                        f.write(f"    Method: {form['method']}\n")
                        f.write(f"    Inputs: {len(form['inputs'])}\n")
                        for inp in form['inputs']:
                            f.write(f"      - Type: {inp['type']}, Name: {inp['name']}")
                            if inp['placeholder']:
                                f.write(f", Placeholder: {inp['placeholder']}")
                            f.write("\n")
                        f.write("\n")
                
                # Tables
                if content['tables']:
                    f.write("TABLES FOUND:\n")
                    for j, table in enumerate(content['tables'], 1):
                        f.write(f"  Table {j}:\n")
                        for row in table:
                            f.write(f"    {' | '.join(str(cell) for cell in row)}\n")
                        f.write("\n")
                
                # Metadata
                if content['metadata']:
                    f.write("METADATA:\n")
                    for key, value in content['metadata'].items():
                        f.write(f"  {key}: {value}\n")
                    f.write("\n")
                
                f.write("=" * 80 + "\n\n")
        
        print(f"Text data saved to {filename}")
        return filename
    
    def load_previous_data(self, filename):
        """Load previous scraping data"""
        try:
            with open(filename, 'r', encoding='utf-8') as f:
                self.previous_data = json.load(f)
            print(f"Loaded previous data from {filename}")
            return True
        except Exception as e:
            print(f"Could not load previous data: {e}")
            return False
    
    def compare_data(self):
        """Compare current data with previous data"""
        self.changes = []
        
        if not self.previous_data:
            print("No previous data to compare with")
            return self.changes
        
        # Check for new pages
        current_urls = set(self.scraped_data.keys())
        previous_urls = set(self.previous_data.keys())
        
        new_pages = current_urls - previous_urls
        removed_pages = previous_urls - current_urls
        common_pages = current_urls & previous_urls
        
        # Report new pages
        for url_hash in new_pages:
            self.changes.append({
                'type': 'new_page',
                'url': self.scraped_data[url_hash]['url'],
                'content': self.scraped_data[url_hash]
            })
        
        # Report removed pages
        for url_hash in removed_pages:
            self.changes.append({
                'type': 'removed_page',
                'url': self.previous_data[url_hash]['url'],
                'content': self.previous_data[url_hash]
            })
        
        # Compare existing pages
        for url_hash in common_pages:
            current = self.scraped_data[url_hash]
            previous = self.previous_data[url_hash]
            
            page_changes = self.compare_page_content(current, previous)
            if page_changes:
                self.changes.append({
                    'type': 'page_updated',
                    'url': current['url'],
                    'changes': page_changes
                })
        
        return self.changes
    
    def compare_page_content(self, current, previous):
        """Compare content of two page versions"""
        changes = []
        
        # Compare title
        if current['title'] != previous['title']:
            changes.append({
                'field': 'title',
                'old': previous['title'],
                'new': current['title']
            })
        
        # Compare text content using difflib
        if current['text_content'] != previous['text_content']:
            diff = list(difflib.unified_diff(
                previous['text_content'].splitlines(),
                current['text_content'].splitlines(),
                lineterm='',
                n=3
            ))
            if diff:
                changes.append({
                    'field': 'text_content',
                    'diff': '\n'.join(diff)
                })
        
        # Compare images - REMOVED (no longer tracking images)
        
        # Compare forms
        if len(current['forms']) != len(previous['forms']) or current['forms'] != previous['forms']:
            changes.append({
                'field': 'forms',
                'old_count': len(previous['forms']),
                'new_count': len(current['forms']),
                'details': 'Form structure changed'
            })
        
        # Compare tables
        if current['tables'] != previous['tables']:
            changes.append({
                'field': 'tables',
                'details': 'Table content changed'
            })
        
        return changes
    
    def save_changes(self, filename=None):
        """Save detected changes to file"""
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"changes/changes_{timestamp}.json"
        
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(self.changes, f, indent=2, ensure_ascii=False)
        
        print(f"Changes saved to {filename}")
        return filename
    
    def print_changes_summary(self):
        """Print a summary of detected changes"""
        if not self.changes:
            print("No changes detected!")
            return
        
        print(f"\n{'='*50}")
        print(f"CHANGES DETECTED: {len(self.changes)} items")
        print(f"{'='*50}")
        
        for i, change in enumerate(self.changes, 1):
            print(f"\n{i}. {change['type'].upper()}")
            print(f"   URL: {change.get('url', 'N/A')}")
            
            if change['type'] == 'new_page':
                print(f"   Title: {change['content']['title']}")
                print(f"   Text length: {len(change['content']['text_content'])} chars")
            
            elif change['type'] == 'removed_page':
                print(f"   Page was removed from the website")
            
            elif change['type'] == 'page_updated':
                print(f"   Changes found: {len(change['changes'])}")
                for page_change in change['changes']:
                    print(f"     - {page_change['field']}")
    
    def cleanup(self):
        """Clean up resources"""
        if hasattr(self, 'driver'):
            self.driver.quit()

# Usage example
def main():
    # Initialize scraper
    base_url = input("Enter the website URL to scrape: ").strip()
    
    scraper = WebsiteScraper(
        base_url=base_url,
        max_depth=2,  # Adjust depth as needed
        delay=1,      # Delay between requests
        use_selenium=True  # Set to False if you don't have Chrome/ChromeDriver
    )
    
    try:
        # Check if there's previous data
        previous_file = input("Enter path to previous data file (or press Enter to skip): ").strip()
        if previous_file and os.path.exists(previous_file):
            scraper.load_previous_data(previous_file)
        
        # Start crawling
        print("Starting website crawl...")
        scraper.crawl_website()
        
        # Save current data in both JSON and text formats
        current_file = scraper.save_data()
        text_file = scraper.save_data_as_text()
        
        # Compare with previous data if available
        if scraper.previous_data:
            print("Comparing with previous data...")
            changes = scraper.compare_data()
            
            if changes:
                scraper.print_changes_summary()
                scraper.save_changes()
            else:
                print("No changes detected!")
        
        print(f"\nScraping completed!")
        print(f"Total pages scraped: {len(scraper.scraped_data)}")
        print(f"JSON data saved to: {current_file}")
        print(f"Text data saved to: {text_file}")
        
    except KeyboardInterrupt:
        print("\nScraping interrupted by user")
    except Exception as e:
        print(f"Error during scraping: {e}")
    finally:
        scraper.cleanup()

if __name__ == "__main__":
    main()