"""
Модуль для обработки данных OSM и расчёта возраста данных по сетке.
"""

from datetime import datetime, timedelta
from functools import partial
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import pyproj
from shapely.geometry import Point, Polygon, box
from shapely.ops import transform


class DataProcessor:
    """Класс для обработки данных OSM и создания сетки анализа."""

    def __init__(self, grid_size_m: int = 500):
        """
        Инициализация процессора данных.

        Args:
            grid_size_m: Размер ячейки сетки в метрах
        """
        self.grid_size_m = grid_size_m
        self.data = None
        self.grid_cells = []
        self.processed_data = []

    def load_osm_data(self, osm_data: Dict) -> None:
        """
        Загрузить и предобработать данные OSM.

        Args:
            osm_data: Данные в формате Overpass JSON
        """
        self.data = osm_data
        elements = osm_data.get("elements", [])

        processed_elements = []

        for element in elements:
            processed_element = self._process_element(element)
            if processed_element:
                processed_elements.append(processed_element)

        self.processed_data = processed_elements
        print(f"Обработано {len(processed_elements)} элементов")

    def _process_element(self, element: Dict) -> Optional[Dict]:
        """
        Обработать отдельный элемент OSM.

        Args:
            element: Элемент OSM

        Returns:
            Обработанный элемент или None
        """
        element_type = element.get("type")
        element_id = element.get("id")
        timestamp = element.get("timestamp")
        tags = element.get("tags", {})

        if not timestamp:
            return None

        # Парсим timestamp
        try:
            last_modified = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError:
            return None

        # Определяем геометрию
        geometry = self._extract_geometry(element)
        if not geometry:
            return None

        # Определяем тип объекта
        object_category = self._categorize_object(tags)

        # Вычисляем возраст в днях
        age_days = (datetime.now().replace(tzinfo=last_modified.tzinfo) - last_modified).days

        return {
            "id": f"{element_type}_{element_id}",
            "type": element_type,
            "category": object_category,
            "geometry": geometry,
            "last_modified": last_modified,
            "age_days": age_days,
            "tags": tags,
        }

    def _extract_geometry(self, element: Dict) -> Optional[Point]:
        """
        Извлечь геометрию элемента как точку (центроид).

        Args:
            element: Элемент OSM

        Returns:
            Point геометрия или None
        """
        element_type = element.get("type")

        if element_type == "node":
            lat = element.get("lat")
            lon = element.get("lon")
            if lat is not None and lon is not None:
                return Point(lon, lat)

        elif element_type == "way":
            # Для way берём центроид из geometry
            geometry = element.get("geometry", [])
            if geometry:
                lats = [node["lat"] for node in geometry]
                lons = [node["lon"] for node in geometry]
                if lats and lons:
                    center_lat = sum(lats) / len(lats)
                    center_lon = sum(lons) / len(lons)
                    return Point(center_lon, center_lat)

        elif element_type == "relation":
            # Для relation пытаемся найти центроид из members
            members = element.get("members", [])
            if members:
                # Упрощённый подход - берём первый узел если есть
                for member in members:
                    if member.get("type") == "node" and "lat" in member and "lon" in member:
                        return Point(member["lon"], member["lat"])

        return None

    def _categorize_object(self, tags: Dict) -> str:
        """
        Определить категорию объекта по тегам.

        Args:
            tags: Теги OSM

        Returns:
            Категория объекта
        """
        if "building" in tags:
            return "buildings"
        elif "highway" in tags:
            return "roads"
        elif any(tag in tags for tag in ["amenity", "shop", "tourism", "leisure", "office"]):
            return "poi"
        else:
            return "other"

    def create_grid(self, bbox: Tuple[float, float, float, float]) -> List[Dict]:
        """
        Создать регулярную сетку для анализа.

        Args:
            bbox: Bounding box (south, west, north, east)

        Returns:
            Список ячеек сетки
        """
        south, west, north, east = bbox

        # Создаём проекцию для работы в метрах
        # Используем UTM проекцию для центра области
        center_lon = (west + east) / 2
        center_lat = (south + north) / 2

        # Определяем UTM зону
        utm_zone = int((center_lon + 180) / 6) + 1
        utm_crs = f"EPSG:{32600 + utm_zone if center_lat >= 0 else 32700 + utm_zone}"

        # Создаём трансформации
        wgs84 = pyproj.CRS("EPSG:4326")
        utm = pyproj.CRS(utm_crs)

        project_to_utm = pyproj.Transformer.from_crs(wgs84, utm, always_xy=True).transform
        project_to_wgs84 = pyproj.Transformer.from_crs(utm, wgs84, always_xy=True).transform

        # Преобразуем bbox в UTM
        sw_utm = project_to_utm(west, south)
        ne_utm = project_to_utm(east, north)

        min_x, min_y = sw_utm
        max_x, max_y = ne_utm

        # Создаём сетку
        grid_cells = []
        cell_id = 0

        x = min_x
        while x < max_x:
            y = min_y
            while y < max_y:
                # Углы ячейки в UTM
                cell_utm = box(x, y, x + self.grid_size_m, y + self.grid_size_m)

                # Преобразуем обратно в WGS84
                utm_coords = list(cell_utm.exterior.coords)
                wgs84_coords = [project_to_wgs84(coord[0], coord[1]) for coord in utm_coords]

                # Создаём полигон в WGS84
                cell_wgs84 = Polygon(wgs84_coords)

                # Центр ячейки
                center_utm = (x + self.grid_size_m / 2, y + self.grid_size_m / 2)
                center_wgs84 = project_to_wgs84(center_utm[0], center_utm[1])

                grid_cells.append(
                    {
                        "id": cell_id,
                        "geometry": cell_wgs84,
                        "center": Point(center_wgs84[0], center_wgs84[1]),
                        "bounds": cell_wgs84.bounds,  # (minx, miny, maxx, maxy)
                        "objects": [],
                        "stats": {},
                    }
                )

                cell_id += 1
                y += self.grid_size_m
            x += self.grid_size_m

        self.grid_cells = grid_cells
        print(f"Создана сетка из {len(grid_cells)} ячеек")
        return grid_cells

    def assign_objects_to_grid(self) -> None:
        """Распределить объекты по ячейкам сетки."""
        if not self.processed_data or not self.grid_cells:
            print("Нет данных для распределения по сетке")
            return

        total_objects = len(self.processed_data)
        print(f"Распределение {total_objects} объектов по {len(self.grid_cells)} ячейкам...")
        
        processed_count = 0
        for obj in self.processed_data:
            obj_point = obj["geometry"]

            # Находим ячейки, которые содержат объект
            for cell in self.grid_cells:
                if cell["geometry"].contains(obj_point):
                    cell["objects"].append(obj)
                    break
            
            processed_count += 1
            # Показываем прогресс каждые 1000 объектов
            if processed_count % 1000 == 0 or processed_count == total_objects:
                progress = (processed_count / total_objects) * 100
                print(f"  Обработано: {processed_count}/{total_objects} ({progress:.1f}%)")

        # Подсчитываем статистику
        non_empty_cells = 0
        for cell in self.grid_cells:
            if cell["objects"]:
                non_empty_cells += 1

        print(f"Объекты распределены по {non_empty_cells} ячейкам из {len(self.grid_cells)}")

    def calculate_grid_statistics(self) -> None:
        """Рассчитать статистику для каждой ячейки сетки."""
        total_cells = len(self.grid_cells)
        print(f"Расчёт статистики для {total_cells} ячеек...")
        
        processed_cells = 0
        for cell in self.grid_cells:
            objects = cell["objects"]

            if not objects:
                cell["stats"] = {
                    "count": 0,
                    "median_age_days": None,
                    "mean_age_days": None,
                    "min_age_days": None,
                    "max_age_days": None,
                    "categories": {},
                }
            else:
                ages = [obj["age_days"] for obj in objects]
                categories = {}

                for obj in objects:
                    category = obj["category"]
                    if category not in categories:
                        categories[category] = 0
                    categories[category] += 1

                cell["stats"] = {
                    "count": len(objects),
                    "median_age_days": np.median(ages),
                    "mean_age_days": np.mean(ages),
                    "min_age_days": min(ages),
                    "max_age_days": max(ages),
                    "categories": categories,
                }
            
            processed_cells += 1
            # Показываем прогресс каждые 100 ячеек
            if processed_cells % 100 == 0 or processed_cells == total_cells:
                progress = (processed_cells / total_cells) * 100
                print(f"  Обработано ячеек: {processed_cells}/{total_cells} ({progress:.1f}%)")

    def get_age_color(self, age_days: Optional[float]) -> str:
        """
        Получить цвет для возраста данных.

        Args:
            age_days: Возраст в днях

        Returns:
            Hex код цвета
        """
        if age_days is None:
            return "#CCCCCC"  # Серый для отсутствующих данных

        # Цветовая шкала согласно ТЗ
        if age_days <= 180:  # 0-6 месяцев
            return "#00FF00"  # Зелёный
        elif age_days <= 540:  # 6-18 месяцев
            return "#FFFF00"  # Жёлтый
        elif age_days <= 1080:  # 18-36 месяцев
            return "#FFA500"  # Оранжевый
        else:  # >36 месяцев
            return "#FF0000"  # Красный

    def get_processed_grid(self) -> List[Dict]:
        """
        Получить обработанную сетку с рассчитанной статистикой.

        Returns:
            Список ячеек сетки со статистикой
        """
        return self.grid_cells

    def export_statistics(self) -> pd.DataFrame:
        """
        Экспортировать статистику в DataFrame.

        Returns:
            DataFrame со статистикой по ячейкам
        """
        data = []

        for cell in self.grid_cells:
            stats = cell["stats"]
            center = cell["center"]

            row = {
                "cell_id": cell["id"],
                "center_lat": center.y,
                "center_lon": center.x,
                "count": stats["count"],
                "median_age_days": stats["median_age_days"],
                "mean_age_days": stats["mean_age_days"],
                "min_age_days": stats["min_age_days"],
                "max_age_days": stats["max_age_days"],
                "color": self.get_age_color(stats["median_age_days"]),
            }

            # Добавляем категории
            categories = stats.get("categories", {})
            for category in ["buildings", "roads", "poi", "other"]:
                row[f"{category}_count"] = categories.get(category, 0)

            data.append(row)

        return pd.DataFrame(data)
