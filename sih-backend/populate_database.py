import csv
import os
import re
import time
from datetime import datetime
import requests
import wikipedia
from dotenv import load_dotenv
import logging

# Import from models and app
from models import db, Monastery, Event, NearbyAttraction, ArchiveItem, AudioGuide
from app import app

# Load environment variables
load_dotenv()

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class DataCollector:
    """Enhanced data collector with better error handling and caching"""
    
    def __init__(self):
        self.google_api_key = os.getenv('GOOGLE_MAPS_API_KEY')
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Monastery360Project/1.0 (contact@monastery360.com)'
        })
        self.session.timeout = 15
        
        # Cache for API responses to avoid repeated calls
        self._location_cache = {}
        self._wikipedia_cache = {}
    
    def get_location_data(self, name, hint="Sikkim, India"):
        """Get location data from Google Places API with caching"""
        cache_key = f"{name}_{hint}"
        if cache_key in self._location_cache:
            return self._location_cache[cache_key]
        
        if not self.google_api_key:
            logger.warning("Google API Key not found. Skipping location data.")
            return None
        
        try:
            # More specific search queries
            queries = [
                f"{name} monastery, {hint}",
                f"{name} gompa, {hint}",
                f"{name}, {hint}",
                f"{name} Buddhist monastery"
            ]
            
            for query in queries:
                params = {
                    'query': query,
                    'key': self.google_api_key,
                    'fields': 'name,geometry,place_id,formatted_address,rating,types'
                }
                
                response = self.session.get(
                    "https://maps.googleapis.com/maps/api/place/textsearch/json",
                    params=params
                )
                response.raise_for_status()
                results = response.json().get('results', [])
                
                # Filter for religious/tourist attractions
                for result in results:
                    types = result.get('types', [])
                    if any(t in types for t in ['place_of_worship', 'tourist_attraction', 'establishment']):
                        loc = result['geometry']['location']
                        location_data = {
                            'latitude': loc['lat'],
                            'longitude': loc['lng'],
                            'pano_id': result['place_id'],
                            'formatted_address': result.get('formatted_address', ''),
                            'rating': result.get('rating', None)
                        }
                        self._location_cache[cache_key] = location_data
                        return location_data
                
                # If no specific match, take the first result
                if results:
                    loc = results[0]['geometry']['location']
                    location_data = {
                        'latitude': loc['lat'],
                        'longitude': loc['lng'],
                        'pano_id': results[0]['place_id'],
                        'formatted_address': results[0].get('formatted_address', ''),
                        'rating': results[0].get('rating', None)
                    }
                    self._location_cache[cache_key] = location_data
                    return location_data
                
                time.sleep(0.1)  # Small delay between queries
        
        except requests.RequestException as e:
            logger.error(f"Google Places API error for {name}: {e}")
        except Exception as e:
            logger.error(f"Unexpected error in location fetch for {name}: {e}")
        
        self._location_cache[cache_key] = None
        return None
    
    def get_wikipedia_data(self, name):
        """Enhanced Wikipedia data extraction with better search and caching"""
        if name in self._wikipedia_cache:
            return self._wikipedia_cache[name]
        
        try:
            # More comprehensive search strategies
            search_queries = [
                f"{name} monastery",
                f"{name} gompa",
                f"{name} Buddhist monastery Sikkim",
                f"{name} Sikkim",
                name
            ]
            
            page = None
            for search_query in search_queries:
                try:
                    search_results = wikipedia.search(search_query, results=5)
                    if not search_results:
                        continue
                    
                    # Try each search result
                    for result in search_results:
                        try:
                            page_candidate = wikipedia.page(result, auto_suggest=False, redirect=True)
                            content_lower = page_candidate.content.lower()
                            
                            # Better relevance scoring
                            relevance_score = 0
                            if 'monastery' in content_lower:
                                relevance_score += 3
                            if 'gompa' in content_lower:
                                relevance_score += 3
                            if 'sikkim' in content_lower:
                                relevance_score += 2
                            if 'buddhist' in content_lower:
                                relevance_score += 2
                            if name.lower() in content_lower:
                                relevance_score += 3
                            
                            if relevance_score >= 4:  # Threshold for relevance
                                page = page_candidate
                                break
                                
                        except wikipedia.exceptions.DisambiguationError as e:
                            # Handle disambiguation pages more intelligently
                            for option in e.options[:3]:  # Try first 3 options
                                if any(term in option.lower() for term in ['monastery', 'gompa', 'sikkim']):
                                    try:
                                        page = wikipedia.page(option, auto_suggest=False, redirect=True)
                                        break
                                    except (wikipedia.exceptions.PageError, wikipedia.exceptions.DisambiguationError):
                                        continue
                            if page:
                                break
                                
                        except wikipedia.exceptions.PageError:
                            continue
                    
                    if page:
                        break
                    
                except Exception as e:
                    logger.warning(f"Search query '{search_query}' failed: {e}")
                    continue
            
            if not page:
                self._wikipedia_cache[name] = None
                return None
            
            # Enhanced era extraction
            era = self._extract_era(page.content)
            
            # Get a better summary
            try:
                summary = wikipedia.summary(page.title, sentences=3)
            except:
                summary = page.summary
            
            wiki_data = {
                'summary': summary,
                'era': era,
                'page_obj': page,
                'url': page.url,
                'references': len(page.references) if hasattr(page, 'references') else 0
            }
            
            self._wikipedia_cache[name] = wiki_data
            return wiki_data
        
        except Exception as e:
            logger.error(f"Wikipedia data fetch error for {name}: {e}")
            self._wikipedia_cache[name] = None
            return None
    
    def _extract_era(self, content):
        """Enhanced era extraction with multiple patterns"""
        patterns = [
            r'(\d{1,2}(?:st|nd|rd|th)\s+century(?:\s+(?:CE|AD|BC))?)',
            r'((?:early|mid|late)\s+\d{1,2}(?:st|nd|rd|th)\s+century)',
            r'(?:built|constructed|established|founded)(?:\s+in)?\s+(\d{3,4}(?:\s*(?:CE|AD|BC))?)',
            r'(\d{3,4}(?:\s*(?:CE|AD|BC))?)',
            r'(circa\s+\d{3,4})',
            r'(c\.\s+\d{3,4})'
        ]
        
        for pattern in patterns:
            matches = re.findall(pattern, content, re.IGNORECASE)
            if matches:
                return matches[0]
        
        return "Unknown"
    
    def get_media_from_wiki(self, page, name):
        """Enhanced media extraction with better filtering and categorization"""
        if not page:
            return []
        
        media = []
        
        # Enhanced categorization keywords
        keywords = {
            'manuscript': ['manuscript', 'scripture', 'text', 'book', 'scroll'],
            'thangka': ['thangka', 'painting', 'art', 'canvas'],
            'mural': ['mural', 'wall', 'fresco'],
            'sculpture': ['sculpture', 'statue', 'carving', 'idol'],
            'relic': ['relic', 'stupa', 'chorten', 'shrine'],
            'architecture': ['architecture', 'building', 'structure', 'temple'],
            'ceremony': ['ceremony', 'ritual', 'festival', 'celebration'],
            'landscape': ['landscape', 'view', 'mountain', 'valley']
        }
        
        # Enhanced filtering - more comprehensive junk detection
        skip_keywords = [
            'map', 'logo', 'flag', 'emblem', 'sound', 'locator', 'mapa', 
            'ambox', 'commons-logo', 'wiki', 'dharma_wheel', 'information', 
            'note', 'bsicon', 'seekpng', 'red_pog', 'timeline', 'edit-icon',
            'crystal', 'folder', 'stub', 'disambig', 'portal', 'category',
            'userbox', 'template', 'navbox',
            # ADD THIS LINE TO FILTER OUT GOLDEN TEMPLE IMAGES
            'gold_temple', 'gold-temple', 'goldentemple', 'golden-temple', 'gold_temple_icon'
        ]
        
        # ADD THESE SPECIFIC FILTERS FOR GOLDEN TEMPLE IMAGES
        golden_temple_patterns = [
            'gold.temple', 'gold.*temple', 'golden.temple', 'golden.*temple',
            'gold_temple', 'gold-temple', 'goldentemple', 'golden-temple'
        ]
        
        try:
            # Make sure we have a valid page object with images
            if not hasattr(page, 'images') or not page.images:
                return []
                
            for image_url in page.images:
                # Skip if this is a golden temple image
                filename = image_url.split('/')[-1].lower()
                
                # Check if this is a golden temple image and skip it
                if any(pattern in filename for pattern in golden_temple_patterns):
                    continue
                    
                # Only process image files
                if not any(ext in image_url.lower() for ext in ['.jpg', '.jpeg', '.png', '.webp', '.gif']):
                    continue
                
                # Skip junk files
                if any(skip_keyword in filename for skip_keyword in skip_keywords):
                    continue
                
                # Skip very generic or small images
                if any(term in filename for term in ['px-', 'thumb', '20px', '30px', '40px']):
                    continue
                
                # Determine document type
                doc_type = 'photograph'  # default
                for dtype, terms in keywords.items():
                    if any(term in filename for term in terms):
                        doc_type = dtype
                        break
                
                # Priority scoring system
                name_parts = [part for part in name.lower().replace('monastery', '').split() if len(part) > 2]
                priority = 3  # default low priority
                
                # Higher priority for images with monastery name
                if any(part in filename for part in name_parts):
                    priority = 1
                elif doc_type == 'photograph':
                    priority = 2
                elif doc_type in ['architecture', 'landscape']:
                    priority = 2
                
                # Create title
                title = filename.split('.')[0].replace('_', ' ').replace('-', ' ').title()
                if len(title) > 50:
                    title = title[:47] + "..."
                
                description = f"A {doc_type.replace('_', ' ')} related to {name}"
                if doc_type == 'photograph':
                    description = f"Historical photograph of {name}"
                elif doc_type == 'architecture':
                    description = f"Architectural view of {name}"
                
                media.append({
                    'title': title,
                    'document_type': doc_type,
                    'file_url': image_url,
                    'description': description,
                    'priority': priority
                })
            
            # Sort by priority and type
            media.sort(key=lambda x: (x['priority'], x['document_type'] != 'photograph'))
            
            # Limit to prevent database bloat
            return media[:15]
        
        except Exception as e:
            logger.error(f"Error extracting media for {name}: {e}")
            return []

def populate_all():
    """Main population function with enhanced error handling"""
    with app.app_context():
        logger.info("--- STARTING DATABASE POPULATION ---")
        
        # 1. WIPE EXISTING DATA
        logger.info("Clearing existing data...")
        try:
            db.session.query(ArchiveItem).delete()
            db.session.query(NearbyAttraction).delete()
            db.session.query(Event).delete()
            db.session.query(AudioGuide).delete()
            db.session.query(Monastery).delete()
            db.session.commit()
            logger.info("✓ Database cleared successfully")
        except Exception as e:
            logger.error(f"Error clearing database: {e}")
            db.session.rollback()
            return False
        
        # 2. READ MONASTERY NAMES
        csv_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'monasteries.csv')
        if not os.path.exists(csv_path):
            logger.error(f"'{csv_path}' not found. Please create it with a 'Name' column.")
            return False
        
        try:
            with open(csv_path, 'r', encoding='utf-8-sig') as f:
                monastery_names = [row['Name'].strip() for row in csv.DictReader(f) if row['Name'].strip()]
        except Exception as e:
            logger.error(f"Error reading CSV file: {e}")
            return False
        
        logger.info(f"Found {len(monastery_names)} monasteries to process")
        
        # 3. PROCESS MONASTERIES
        collector = DataCollector()
        successful_count = 0
        
        for i, name in enumerate(monastery_names, 1):
            logger.info(f"\nProcessing {i}/{len(monastery_names)}: {name}")
            
            try:
                # Get location and Wikipedia data
                location = collector.get_location_data(name)
                wiki_data = collector.get_wikipedia_data(name)
                
                # Create monastery record
                monastery = Monastery(
                    name=name,
                    description=wiki_data['summary'] if wiki_data else f"A historic Buddhist monastery in Sikkim known for its spiritual significance and cultural heritage.",
                    era=wiki_data['era'] if wiki_data else "Unknown",
                    latitude=location['latitude'] if location else None,
                    longitude=location['longitude'] if location else None,
                    pano_id=location['pano_id'] if location else None,
                    wikipedia_url=wiki_data['url'] if wiki_data else None,
                    overview_text=wiki_data['page_obj'].content[:2000] + "..." if wiki_data and wiki_data.get('page_obj') else "Detailed information about this monastery is being researched and will be updated soon.",
                    data_last_updated=datetime.utcnow()
                )
                
                # Get media items
                media = collector.get_media_from_wiki(
                    wiki_data.get('page_obj') if wiki_data else None, name
                )
                
                # Set main image
                photo_media = [m for m in media if m['document_type'] == 'photograph']
                if photo_media:
                    monastery.image_url = photo_media[0]['file_url']
                elif media:
                    monastery.image_url = media[0]['file_url']
                else:
                    monastery.image_url = 'https://via.placeholder.com/800x600/e2e8f0/4a5568?text=No+Image+Available'
                
                # Save monastery
                db.session.add(monastery)
                db.session.commit()
                
                # Add archive items
                for item in media:
                    archive_item = ArchiveItem(
                        title=item['title'],
                        document_type=item['document_type'],
                        file_url=item['file_url'],
                        description=item['description'],
                        monastery_id=monastery.id
                    )
                    db.session.add(archive_item)
                
                db.session.commit()
                successful_count += 1
                logger.info(f"✓ Successfully saved {name} with {len(media)} media items")
                
            except Exception as e:
                logger.error(f"✗ Failed to process {name}: {e}")
                db.session.rollback()
                continue
            
            # Rate limiting to avoid overwhelming APIs
            time.sleep(1)
        
        # 4. POPULATE HARDCODED DATA
        logger.info(f"\nMonasteries processed: {successful_count}/{len(monastery_names)}")
        logger.info("Loading events, attractions, and audio guides...")
        
        # Load Events
        events_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'events.csv')
        events_loaded = 0
        if os.path.exists(events_path):
            try:
                with open(events_path, 'r', encoding='utf-8-sig') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        try:
                            date_obj = None
                            if row.get('Date'):
                                date_obj = datetime.strptime(row['Date'], '%Y-%m-%d').date()
                            
                            event = Event(
                                name=row['EventName'],
                                date=date_obj,
                                description=row['Description'],
                                location=row['Location']
                            )
                            db.session.add(event)
                            events_loaded += 1
                        except Exception as e:
                            logger.error(f"Error loading event {row.get('EventName', 'Unknown')}: {e}")
                            continue
                
                db.session.commit()
                logger.info(f"✓ Loaded {events_loaded} events")
            except Exception as e:
                logger.error(f"Error loading events file: {e}")
        
        # Load Attractions
        attractions_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'attractions.csv')
        attractions_loaded = 0
        if os.path.exists(attractions_path):
            try:
                with open(attractions_path, 'r', encoding='utf-8-sig') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        try:
                            attraction = NearbyAttraction(
                                name=row['Name'],
                                attraction_type=row['AttractionType'],
                                description=row['Description'],
                                latitude=float(row['Latitude']) if row['Latitude'] else None,
                                longitude=float(row['Longitude']) if row['Longitude'] else None
                            )
                            db.session.add(attraction)
                            attractions_loaded += 1
                        except Exception as e:
                            logger.error(f"Error loading attraction {row.get('Name', 'Unknown')}: {e}")
                            continue
                
                db.session.commit()
                logger.info(f"✓ Loaded {attractions_loaded} attractions")
            except Exception as e:
                logger.error(f"Error loading attractions file: {e}")
        
        # Load Audio Guides
        audio_guides = [
            {
                'title': 'Introduction to Rumtek Monastery',
                'monastery': 'Rumtek Monastery',
                'duration': '5:30',
                'audio_url': '/api/audio/sample',
                'description': 'A guided tour of the history and architecture of Rumtek Monastery'
            },
            {
                'title': 'Spiritual Significance of Tashiding',
                'monastery': 'Tashiding Monastery',
                'duration': '4:15',
                'audio_url': '/api/audio/sample',
                'description': 'Learn about the spiritual importance of Tashiding Monastery'
            },
            {
                'title': 'History of Pemayangtse Monastery',
                'monastery': 'Pemayangtse Monastery',
                'duration': '6:45',
                'audio_url': '/api/audio/sample',
                'description': 'Discover the rich history of one of Sikkim\'s oldest monasteries'
            }
        ]
        
        for guide in audio_guides:
            try:
                audio_guide = AudioGuide(
                    title=guide['title'],
                    monastery=guide['monastery'],
                    duration=guide['duration'],
                    audio_url=guide['audio_url'],
                    description=guide['description']
                )
                db.session.add(audio_guide)
            except Exception as e:
                logger.error(f"Error loading audio guide {guide.get('title', 'Unknown')}: {e}")
                continue
        
        db.session.commit()
        logger.info(f"✓ Loaded {len(audio_guides)} audio guides")
        
        logger.info("\n🎉 DATABASE POPULATION COMPLETE!")
        logger.info(f"Summary:")
        logger.info(f"  - Monasteries: {successful_count}/{len(monastery_names)}")
        logger.info(f"  - Events: {events_loaded}")
        logger.info(f"  - Attractions: {attractions_loaded}")
        logger.info(f"  - Audio Guides: {len(audio_guides)}")
        logger.info(f"\nYou can now run 'python app.py' to start the backend server.")
        
        return True

if __name__ == '__main__':
    success = populate_all()
    if not success:
        logger.error("Population failed. Please check the logs and try again.")
        exit(1)