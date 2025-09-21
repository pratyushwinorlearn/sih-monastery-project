from flask import Flask, jsonify, request, send_file
from flask_cors import CORS
from datetime import datetime
import os
from dotenv import load_dotenv
import logging
import requests
from functools import lru_cache
import time
import json
import sqlite3
from pathlib import Path
import math

# Import models
from models import db, Monastery, Event, NearbyAttraction, ArchiveItem, AudioGuide

# --- SETUP ---
load_dotenv()
logging.basicConfig(level=logging.INFO)
app = Flask(__name__)
CORS(app)

database_url = os.getenv('DATABASE_URL')
if not database_url:
    raise ValueError("FATAL ERROR: DATABASE_URL is not set in the .env file!")

app.config['SQLALCHEMY_DATABASE_URI'] = database_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'dev-key-change-in-production')

# Initialize db with app
db.init_app(app)

# --- CACHING AND RATE LIMITING ---
@lru_cache(maxsize=100)
def get_cached_translation(text, target_language):
    """Cache translations to avoid repeated API calls"""
    return _translate_text(text, target_language)

def _translate_text(text, target_language):
    """Internal translation function"""
    api_key = os.getenv('GOOGLE_TRANSLATE_API_KEY') or os.getenv('GOOGLE_MAPS_API_KEY')
    if not api_key:
        app.logger.warning("Translation API key not configured")
        return text
    
    try:
        url = 'https://translation.googleapis.com/language/translate/v2'
        params = {'q': text, 'target': target_language, 'key': api_key}
        response = requests.post(url, data=params, timeout=10)
        response.raise_for_status()
        return response.json()['data']['translations'][0]['translatedText']
    except Exception as e:
        app.logger.error(f"Translation failed: {e}")
        return text

# --- External API Integrations ---
def get_event_registration_links(event_name, location):
    """Get registration links from external booking platforms"""
    event_platforms = {
        "Eventbrite": f"https://www.eventbrite.com/e/{event_name.replace(' ', '-')}-tickets",
        "BookMyShow": f"https://in.bookmyshow.com/events/{event_name.replace(' ', '-')}",
        "Explara": f"https://www.explara.com/e/{event_name.replace(' ', '-')}"
    }
    
    return [
        {"platform": platform, "url": url}
        for platform, url in event_platforms.items()
    ]

def calculate_distance(lat1, lon1, lat2, lon2):
    """Calculate distance between two coordinates using Haversine formula"""
    R = 6371  # Earth radius in kilometers
    
    lat1_rad = math.radians(lat1)
    lon1_rad = math.radians(lon1)
    lat2_rad = math.radians(lat2)
    lon2_rad = math.radians(lon2)
    
    dlon = lon2_rad - lon1_rad
    dlat = lat2_rad - lat1_rad
    
    a = math.sin(dlat/2)**2 + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(dlon/2)**2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))
    
    return R * c

def get_nearby_audio_guides(latitude, longitude, radius_km=5):
    """Get location-based audio guides using GPS coordinates"""
    try:
        monasteries = Monastery.query.all()
        nearby_guides = []
        
        for monastery in monasteries:
            if monastery.latitude and monastery.longitude:
                distance = calculate_distance(
                    latitude, longitude, 
                    monastery.latitude, monastery.longitude
                )
                
                if distance <= radius_km:
                    guides = AudioGuide.query.filter_by(monastery=monastery.name).all()
                    for guide in guides:
                        nearby_guides.append({
                            'id': guide.id,
                            'title': guide.title,
                            'monastery': guide.monastery,
                            'distance': f"{distance:.1f} km away",
                            'audio_url': guide.audio_url,
                            'description': guide.description
                        })
        
        return nearby_guides[:5]
        
    except Exception as e:
        app.logger.error(f"Error getting nearby audio guides: {e}")
        return []

# --- AI-Powered Search Functions ---
def preprocess_text(text):
    """Basic text preprocessing for search"""
    if not text:
        return ""
    return text.lower().strip()

def calculate_relevance_score(monastery, query_terms):
    """Calculate relevance score for search results"""
    score = 0
    name = preprocess_text(monastery.get('Name', ''))
    era = preprocess_text(monastery.get('Era', ''))
    description = preprocess_text(monastery.get('Description', ''))
    
    for term in query_terms:
        if term in name:
            score += 5
        if term in era:
            score += 3
        if term in description:
            score += 1
    
    return score

def ai_search_monasteries(query, monasteries):
    """AI-powered search with relevance scoring"""
    if not query or not query.strip():
        return []
    
    query_terms = [preprocess_text(term) for term in query.split() if term.strip()]
    
    scored_monasteries = []
    for monastery in monasteries:
        score = calculate_relevance_score(monastery, query_terms)
        if score > 0:
            scored_monasteries.append((score, monastery))
    
    scored_monasteries.sort(key=lambda x: x[0], reverse=True)
    
    return [monastery for score, monastery in scored_monasteries]

# --- API ENDPOINTS ---
@app.route('/api/config')
def get_config():
    return jsonify({
        'backendUrl': os.getenv('BACKEND_URL', 'http://localhost:5001'),
        'hasTranslation': bool(os.getenv('GOOGLE_TRANSLATE_API_KEY') or os.getenv('GOOGLE_MAPS_API_KEY')),
        'googleMapsApiKey': os.getenv('GOOGLE_MAPS_API_KEY', ''),
        'supportedLanguages': ['hi', 'ne', 'bn', 'en']
    })

@app.route('/api/monasteries')
def get_monasteries():
    try:
        monasteries = Monastery.query.all()
        return jsonify([{
            'MonasteryID': str(m.id),
            'Name': m.name,
            'Era': m.era,
            'Description': m.description,
            'ImageURL': m.image_url,
            'Latitude': m.latitude,
            'Longitude': m.longitude,
            'PanoID': m.pano_id,
            'WikipediaURL': m.wikipedia_url,
            'OverviewText': m.overview_text,
            'LastUpdated': m.data_last_updated.isoformat() if m.data_last_updated else None
        } for m in monasteries])
    except Exception as e:
        app.logger.error(f"Error fetching monasteries: {e}")
        return jsonify({'error': 'Failed to fetch monasteries'}), 500

@app.route('/api/monastery/<int:monastery_id>')
def get_monastery_detail(monastery_id):
    try:
        monastery = Monastery.query.get_or_404(monastery_id)
        return jsonify({
            'MonasteryID': str(monastery.id),
            'Name': monastery.name,
            'Era': monastery.era,
            'Description': monastery.description,
            'ImageURL': monastery.image_url,
            'Latitude': monastery.latitude,
            'Longitude': monastery.longitude,
            'PanoID': monastery.pano_id,
            'WikipediaURL': monastery.wikipedia_url,
            'OverviewText': monastery.overview_text,
            'LastUpdated': monastery.data_last_updated.isoformat() if monastery.data_last_updated else None
        })
    except Exception as e:
        app.logger.error(f"Error fetching monastery {monastery_id}: {e}")
        return jsonify({'error': 'Monastery not found'}), 404

@app.route('/api/monastery/<int:monastery_id>/archives')
def get_archives_for_monastery(monastery_id):
    try:
        monastery = Monastery.query.get_or_404(monastery_id)
        items = ArchiveItem.query.filter_by(monastery_id=monastery_id).all()
        return jsonify([{
            'id': i.id,
            'title': i.title,
            'document_type': i.document_type,
            'file_url': i.file_url,
            'description': i.description
        } for i in items])
    except Exception as e:
        app.logger.error(f"Error fetching archives for monastery {monastery_id}: {e}")
        return jsonify({'error': 'Failed to fetch archives'}), 500

@app.route('/api/events')
def get_all_events():
    try:
        events = Event.query.order_by(Event.date.asc()).all()
        events_with_registration = []
        
        for event in events:
            event_data = {
                'EventID': event.id,
                'EventName': event.name,
                'Date': event.date.strftime('%Y-%m-%d') if event.date else None,
                'Description': event.description,
                'Location': event.location,
                'registration_links': get_event_registration_links(event.name, event.location)
            }
            events_with_registration.append(event_data)
            
        return jsonify(events_with_registration)
    except Exception as e:
        app.logger.error(f"Error fetching events: {e}")
        return jsonify({'error': 'Failed to fetch events'}), 500

@app.route('/api/attractions')
def get_all_attractions():
    try:
        attractions = NearbyAttraction.query.all()
        return jsonify([{
            'AttractionID': a.id,
            'Name': a.name,
            'AttractionType': a.attraction_type,
            'Description': a.description,
            'Latitude': a.latitude,
            'Longitude': a.longitude
        } for a in attractions])
    except Exception as e:
        app.logger.error(f"Error fetching attractions: {e}")
        return jsonify({'error': 'Failed to fetch attractions'}), 500

@app.route('/api/audio-guides')
def get_audio_guides():
    try:
        guides = AudioGuide.query.all()
        return jsonify([{
            'id': g.id,
            'title': g.title,
            'monastery': g.monastery,
            'duration': g.duration,
            'audio_url': g.audio_url,
            'description': g.description
        } for g in guides])
    except Exception as e:
        app.logger.error(f"Error fetching audio guides: {e}")
        return jsonify({'error': 'Failed to fetch audio guides'}), 500

@app.route('/api/audio-guides/nearby')
def get_nearby_audio_guides_endpoint():
    """Get audio guides based on user's current location"""
    try:
        latitude = request.args.get('lat', type=float)
        longitude = request.args.get('lng', type=float)
        
        if not latitude or not longitude:
            return jsonify({'error': 'Latitude and longitude parameters required'}), 400
        
        guides = get_nearby_audio_guides(latitude, longitude)
        return jsonify(guides)
        
    except Exception as e:
        app.logger.error(f"Error fetching nearby audio guides: {e}")
        return jsonify({'error': 'Failed to fetch nearby audio guides'}), 500

@app.route('/api/audio/sample')
def get_sample_audio():
    """Serve a sample audio file"""
    try:
        sample_audio_path = 'static/audio/sample-guide.mp3'
        if os.path.exists(sample_audio_path):
            return send_file(sample_audio_path, as_attachment=False)
        else:
            return jsonify({'message': 'Sample audio file not found'}), 404
    except Exception as e:
        app.logger.error(f"Error serving audio: {e}")
        return jsonify({'error': 'Failed to serve audio'}), 500

@app.route('/api/translate', methods=['POST'])
def translate_text():
    try:
        data = request.json
        if not data:
            return jsonify({'error': 'No JSON data provided'}), 400
        
        text_to_translate = data.get('text', '').strip()
        target_language = data.get('target_language', 'hi')
        
        if not text_to_translate:
            return jsonify({'error': 'No text provided for translation'}), 400
        
        if len(text_to_translate) > 5000:
            return jsonify({'error': 'Text too long for translation'}), 400
        
        translated_text = get_cached_translation(text_to_translate, target_language)
        return jsonify({'translated_text': translated_text})
        
    except ValueError as e:
        app.logger.error(f"Translation configuration error: {e}")
        return jsonify({'error': 'Translation service not configured'}), 500
    except requests.exceptions.RequestException as e:
        app.logger.error(f"Translation API error: {e}")
        return jsonify({'error': 'Translation service temporarily unavailable'}), 503
    except Exception as e:
        app.logger.error(f"Unexpected translation error: {e}")
        return jsonify({'error': 'Translation failed'}), 500

@app.route('/api/stats')
def get_statistics():
    try:
        total_monasteries = Monastery.query.count()
        with_location = Monastery.query.filter(
            Monastery.latitude.isnot(None), 
            Monastery.longitude.isnot(None)
        ).count()
        total_archives = ArchiveItem.query.count()
        total_events = Event.query.count()
        
        era_stats = db.session.query(
            Monastery.era, 
            db.func.count(Monastery.id)
        ).group_by(Monastery.era).all()
        
        return jsonify({
            'totalMonasteries': total_monasteries,
            'withLocation': with_location,
            'totalArchives': total_archives,
            'totalEvents': total_events,
            'eraBreakdown': [{'era': era, 'count': count} for era, count in era_stats]
        })
    except Exception as e:
        app.logger.error(f"Error fetching statistics: {e}")
        return jsonify({'error': 'Failed to fetch statistics'}), 500

@app.route('/api/search')
def search_monasteries():
    try:
        query = request.args.get('q', '').strip()
        if not query:
            return jsonify([])
        
        monasteries = Monastery.query.all()
        monastery_dicts = [{
            'MonasteryID': str(m.id),
            'Name': m.name,
            'Era': m.era,
            'Description': m.description,
            'ImageURL': m.image_url,
            'Latitude': m.latitude,
            'Longitude': m.longitude
        } for m in monasteries]
        
        results = ai_search_monasteries(query, monastery_dicts)
        
        return jsonify(results[:20])
        
    except Exception as e:
        app.logger.error(f"Search error: {e}")
        return jsonify({'error': 'Search failed'}), 500

# Health check endpoint
@app.route('/api/health')
def health_check():
    try:
        db.session.execute('SELECT 1')
        return jsonify({'status': 'healthy', 'timestamp': datetime.utcnow().isoformat()})
    except Exception as e:
        app.logger.error(f"Health check failed: {e}")
        return jsonify({'status': 'unhealthy', 'error': str(e)}), 500

@app.route('/')
def index(): 
    return """
    <h1>Monastery 360 Backend</h1>
    <p>API Status: Running</p>
    <p>Available endpoints:</p>
    <ul>
        <li><a href="/api/health">/api/health</a> - Health check</li>
        <li><a href="/api/monasteries">/api/monasteries</a> - All monasteries</li>
        <li><a href="/api/events">/api/events</a> - All events</li>
        <li><a href="/api/attractions">/api/attractions</a> - All attractions</li>
        <li><a href="/api/stats">/api/stats</a> - Statistics</li>
        <li><a href="/api/audio-guides">/api/audio-guides</a> - Audio guides</li>
        <li><a href="/api/audio-guides/nearby">/api/audio-guides/nearby</a> - Nearby audio guides</li>
    </ul>
    """

# Error handlers
@app.errorhandler(404)
def not_found_error(error):
    return jsonify({'error': 'Not found'}), 404

@app.errorhandler(500)
def internal_error(error):
    db.session.rollback()
    return jsonify({'error': 'Internal server error'}), 500

if __name__ == '__main__':
    with app.app_context():
        try:
            db.create_all()
            app.logger.info("Database tables created successfully")
        except Exception as e:
            app.logger.error(f"Database initialization error: {e}")
    
    port = int(os.getenv('PORT', 5001))
    debug = os.getenv('FLASK_ENV') == 'development'
    app.run(debug=debug, host='0.0.0.0', port=port)