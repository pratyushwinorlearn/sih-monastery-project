from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, UTC

db = SQLAlchemy()

class Monastery(db.Model):
    __tablename__ = 'monastery'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False, unique=True)
    era = db.Column(db.String(50))
    description = db.Column(db.Text)
    image_url = db.Column(db.Text)
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    overview_text = db.Column(db.Text)
    pano_id = db.Column(db.String(255))
    wikipedia_url = db.Column(db.Text)
    data_last_updated = db.Column(db.DateTime, default=lambda: datetime.now(UTC))
    archive_items = db.relationship('ArchiveItem', back_populates='monastery', lazy=True, cascade="all, delete-orphan")
    nearby_attractions = db.relationship('NearbyAttraction', backref='monastery', lazy=True, cascade="all, delete-orphan")
    events = db.relationship('Event', backref='monastery', lazy=True, cascade="all, delete-orphan")

class ArchiveItem(db.Model):
    __tablename__ = 'archive_item'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    title = db.Column(db.String(200), nullable=False)
    document_type = db.Column(db.String(50))
    file_url = db.Column(db.Text, nullable=False)
    description = db.Column(db.Text)
    monastery_id = db.Column(db.Integer, db.ForeignKey('monastery.id'), nullable=False)
    monastery = db.relationship('Monastery', back_populates='archive_items')

class NearbyAttraction(db.Model):
    __tablename__ = 'nearby_attraction'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    attraction_type = db.Column(db.String(100))
    description = db.Column(db.Text)
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    monastery_id = db.Column(db.Integer, db.ForeignKey('monastery.id'), nullable=True)

class Event(db.Model):
    __tablename__ = 'event'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    date = db.Column(db.Date)
    description = db.Column(db.Text)
    location = db.Column(db.String(200))
    monastery_id = db.Column(db.Integer, db.ForeignKey('monastery.id'), nullable=True)

class AudioGuide(db.Model):
    __tablename__ = 'audio_guide'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    monastery = db.Column(db.String(100), nullable=False)
    duration = db.Column(db.String(20))
    audio_url = db.Column(db.Text, nullable=False)
    description = db.Column(db.Text)