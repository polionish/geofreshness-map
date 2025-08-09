"""
Модуль для работы с Overpass API и загрузки данных OpenStreetMap.
"""

import json
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

import requests


class OverpassAPI:
    """Класс для работы с Overpass API."""

    def __init__(self, base_url: str = "https://overpass-api.de/api/interpreter"):
        self.base_url = base_url
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "geofreshness-map/1.0 (https://github.com/user/geofreshness-map)"})

    def build_query(
        self, bbox: Tuple[float, float, float, float], object_types: List[str], date_filter: Optional[str] = None
    ) -> str:
        """
        Построить Overpass QL запрос для получения данных.

        Args:
            bbox: Bounding box (south, west, north, east)
            object_types: Типы объектов ['buildings', 'roads', 'poi']
            date_filter: Фильтр по дате в формате ISO (опционально)

        Returns:
            Строка с Overpass QL запросом
        """
        south, west, north, east = bbox
        bbox_str = f"{south},{west},{north},{east}"

        # Базовые настройки запроса
        query_parts = ["[out:json][timeout:60];", "("]

        # Добавляем запросы для разных типов объектов
        if "buildings" in object_types:
            query_parts.extend([f'way["building"]({bbox_str});', f'relation["building"]({bbox_str});'])

        if "roads" in object_types:
            query_parts.extend([f'way["highway"]({bbox_str});', f'relation["highway"]({bbox_str});'])

        if "poi" in object_types:
            # POI включают различные amenity, shop, tourism и другие теги
            poi_tags = ["amenity", "shop", "tourism", "leisure", "office"]
            for tag in poi_tags:
                query_parts.extend(
                    [f'node["{tag}"]({bbox_str});', f'way["{tag}"]({bbox_str});', f'relation["{tag}"]({bbox_str});']
                )

        query_parts.append(");")

        # Добавляем вывод с метаданными (включая timestamp)
        query_parts.append("out meta geom;")

        return "\n".join(query_parts)

    def fetch_data(
        self, bbox: Tuple[float, float, float, float], object_types: List[str], date_filter: Optional[str] = None
    ) -> Dict:
        """
        Загрузить данные из Overpass API.

        Args:
            bbox: Bounding box (south, west, north, east)
            object_types: Типы объектов для загрузки
            date_filter: Фильтр по дате (опционально)

        Returns:
            Словарь с данными в формате Overpass JSON
        """
        query = self.build_query(bbox, object_types, date_filter)

        try:
            response = self.session.post(self.base_url, data=query, timeout=120)
            response.raise_for_status()

            data = response.json()

            # Проверяем наличие ошибок в ответе
            if "remark" in data:
                print(f"Overpass API remark: {data['remark']}")

            return data

        except requests.exceptions.RequestException as e:
            print(f"Ошибка при запросе к Overpass API: {e}")
            raise
        except json.JSONDecodeError as e:
            print(f"Ошибка при парсинге JSON ответа: {e}")
            raise

    def get_city_bbox(self, city_name: str) -> Optional[Tuple[float, float, float, float]]:
        """
        Получить bounding box для города по его названию.

        Args:
            city_name: Название города

        Returns:
            Tuple с координатами (south, west, north, east) или None
        """
        # Используем Nominatim API для геокодирования
        nominatim_url = "https://nominatim.openstreetmap.org/search"
        params = {"q": city_name, "format": "json", "limit": 1, "extratags": 1, "addressdetails": 1}

        try:
            headers = {
                'User-Agent': 'geofreshness-map/1.0 (https://github.com/user/geofreshness-map)'
            }
            response = requests.get(nominatim_url, params=params, headers=headers, timeout=10)
            response.raise_for_status()

            results = response.json()
            if not results:
                return None

            result = results[0]
            bbox = result.get("boundingbox")

            if bbox:
                # Nominatim возвращает [south, north, west, east]
                # Нам нужно [south, west, north, east]
                south, north, west, east = map(float, bbox)
                return (south, west, north, east)

            return None

        except requests.exceptions.RequestException as e:
            print(f"Ошибка при геокодировании города {city_name}: {e}")
            return None

    def create_bbox_from_center(self, lat: float, lon: float, radius_km: float) -> Tuple[float, float, float, float]:
        """
        Создать bounding box из центральной точки и радиуса.

        Args:
            lat: Широта центра
            lon: Долгота центра
            radius_km: Радиус в километрах

        Returns:
            Tuple с координатами (south, west, north, east)
        """
        # Приблизительное преобразование км в градусы
        # 1 градус широты ≈ 111 км
        # 1 градус долготы ≈ 111 км * cos(latitude)
        import math

        lat_offset = radius_km / 111.0
        lon_offset = radius_km / (111.0 * math.cos(math.radians(lat)))

        south = lat - lat_offset
        north = lat + lat_offset
        west = lon - lon_offset
        east = lon + lon_offset

        return (south, west, north, east)


def save_data_to_file(data: Dict, filename: str) -> None:
    """
    Сохранить данные в JSON файл.

    Args:
        data: Данные для сохранения
        filename: Имя файла
    """
    import os

    os.makedirs("data", exist_ok=True)

    filepath = f"data/{filename}"
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"Данные сохранены в {filepath}")


def load_data_from_file(filename: str) -> Optional[Dict]:
    """
    Загрузить данные из JSON файла.

    Args:
        filename: Имя файла

    Returns:
        Загруженные данные или None
    """
    filepath = f"data/{filename}"
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        print(f"Файл {filepath} не найден")
        return None
    except json.JSONDecodeError as e:
        print(f"Ошибка при чтении JSON из {filepath}: {e}")
        return None
