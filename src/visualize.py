"""
Модуль для создания интерактивной карты с тепловой картой свежести данных.
"""

import json
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import folium
import pandas as pd
from folium import plugins


class MapVisualizer:
    """Класс для создания интерактивной карты."""

    def __init__(self, center_coords: Tuple[float, float], zoom_start: int = 12):
        """
        Инициализация визуализатора карты.

        Args:
            center_coords: Координаты центра карты (lat, lon)
            zoom_start: Начальный уровень масштабирования
        """
        self.center_coords = center_coords
        self.zoom_start = zoom_start
        self.map = None
        self.grid_layer = None
        self.layers = {}

    def create_base_map(self) -> folium.Map:
        """
        Создать базовую карту.

        Returns:
            Объект карты Folium
        """
        self.map = folium.Map(location=self.center_coords, zoom_start=self.zoom_start, tiles="OpenStreetMap")

        # Добавляем альтернативные тайлы
        folium.TileLayer(tiles="CartoDB positron", name="CartoDB Positron", attr="CartoDB").add_to(self.map)

        folium.TileLayer(tiles="CartoDB dark_matter", name="CartoDB Dark", attr="CartoDB").add_to(self.map)

        return self.map

    def add_grid_heatmap(self, grid_data: pd.DataFrame, metric: str = "median_age_days") -> None:
        """
        Добавить тепловую карту на основе сетки.

        Args:
            grid_data: DataFrame с данными сетки
            metric: Метрика для отображения
        """
        if self.map is None:
            self.create_base_map()

        # Создаём группу слоёв для тепловой карты
        heatmap_group = folium.FeatureGroup(name="Тепловая карта свежести данных")

        for _, row in grid_data.iterrows():
            if row["count"] == 0:
                continue  # Пропускаем пустые ячейки

            age_days = row[metric]
            if pd.isna(age_days):
                continue

            # Определяем цвет и прозрачность
            color = row["color"]
            opacity = min(0.8, max(0.3, row["count"] / 50))  # Прозрачность зависит от количества объектов

            # Создаём квадрат для ячейки сетки
            # Приблизительный размер ячейки в градусах (для 500м)
            cell_size_deg = 0.0045  # Примерно 500м на широте ~55°

            lat, lon = row["center_lat"], row["center_lon"]
            bounds = [
                [lat - cell_size_deg / 2, lon - cell_size_deg / 2],
                [lat + cell_size_deg / 2, lon + cell_size_deg / 2],
            ]

            # Создаём всплывающую подсказку
            popup_text = self._create_popup_text(row)

            # Добавляем прямоугольник
            folium.Rectangle(
                bounds=bounds,
                color=color,
                fill=True,
                fillColor=color,
                fillOpacity=opacity,
                weight=1,
                popup=folium.Popup(popup_text, max_width=300),
                tooltip=f"Возраст: {age_days:.0f} дней, Объектов: {row['count']}",
            ).add_to(heatmap_group)

        heatmap_group.add_to(self.map)
        self.layers["heatmap"] = heatmap_group

    def add_category_layers(self, grid_data: pd.DataFrame) -> None:
        """
        Добавить слои для разных категорий объектов.

        Args:
            grid_data: DataFrame с данными сетки
        """
        if self.map is None:
            self.create_base_map()

        categories = {
            "buildings": {"name": "Здания", "color": "#FF6B6B"},
            "roads": {"name": "Дороги", "color": "#4ECDC4"},
            "poi": {"name": "POI", "color": "#45B7D1"},
            "other": {"name": "Прочее", "color": "#96CEB4"},
        }

        for category, config in categories.items():
            category_group = folium.FeatureGroup(
                name=f"{config['name']} ({category})", show=False  # По умолчанию скрыты
            )

            for _, row in grid_data.iterrows():
                count_col = f"{category}_count"
                if count_col not in row or row[count_col] == 0:
                    continue

                count = row[count_col]
                age_days = row["median_age_days"]

                if pd.isna(age_days):
                    continue

                # Размер маркера зависит от количества объектов
                radius = min(20, max(5, count / 2))

                # Цвет зависит от возраста
                color = self._get_age_color(age_days)

                lat, lon = row["center_lat"], row["center_lon"]

                folium.CircleMarker(
                    location=[lat, lon],
                    radius=radius,
                    color=config["color"],
                    fillColor=color,
                    fillOpacity=0.7,
                    weight=2,
                    popup=f"{config['name']}: {count} объектов<br>Возраст: {age_days:.0f} дней",
                    tooltip=f"{config['name']}: {count}",
                ).add_to(category_group)

            category_group.add_to(self.map)
            self.layers[category] = category_group

    def add_legend(self) -> None:
        """Добавить легенду на карту."""
        if self.map is None:
            return

        legend_html = """
        <div style="position: fixed; 
                    bottom: 50px; left: 50px; width: 200px; height: 120px; 
                    background-color: white; border:2px solid grey; z-index:9999; 
                    font-size:14px; padding: 10px">
        <h4>Свежесть данных OSM</h4>
        <p><i class="fa fa-square" style="color:#00FF00"></i> 0-6 месяцев</p>
        <p><i class="fa fa-square" style="color:#FFFF00"></i> 6-18 месяцев</p>
        <p><i class="fa fa-square" style="color:#FFA500"></i> 18-36 месяцев</p>
        <p><i class="fa fa-square" style="color:#FF0000"></i> >36 месяцев</p>
        </div>
        """

        self.map.get_root().html.add_child(folium.Element(legend_html))

    def add_statistics_panel(self, grid_data: pd.DataFrame) -> None:
        """
        Добавить панель со статистикой.

        Args:
            grid_data: DataFrame с данными сетки
        """
        if self.map is None:
            return

        # Рассчитываем общую статистику
        total_cells = len(grid_data)
        non_empty_cells = len(grid_data[grid_data["count"] > 0])
        total_objects = grid_data["count"].sum()

        # Статистика по возрасту
        valid_ages = grid_data[grid_data["median_age_days"].notna()]["median_age_days"]
        if len(valid_ages) > 0:
            avg_age = valid_ages.mean()
            median_age = valid_ages.median()
        else:
            avg_age = median_age = 0

        # Статистика по категориям
        buildings_count = grid_data["buildings_count"].sum()
        roads_count = grid_data["roads_count"].sum()
        poi_count = grid_data["poi_count"].sum()
        other_count = grid_data["other_count"].sum()

        stats_html = f"""
        <div style="position: fixed; 
                    top: 10px; right: 10px; width: 250px; 
                    background-color: white; border:2px solid grey; z-index:9999; 
                    font-size:12px; padding: 10px">
        <h4>Статистика анализа</h4>
        <p><strong>Ячеек сетки:</strong> {total_cells}</p>
        <p><strong>С данными:</strong> {non_empty_cells}</p>
        <p><strong>Всего объектов:</strong> {total_objects:,}</p>
        <hr>
        <p><strong>Средний возраст:</strong> {avg_age:.0f} дней</p>
        <p><strong>Медианный возраст:</strong> {median_age:.0f} дней</p>
        <hr>
        <p><strong>Здания:</strong> {buildings_count:,}</p>
        <p><strong>Дороги:</strong> {roads_count:,}</p>
        <p><strong>POI:</strong> {poi_count:,}</p>
        <p><strong>Прочее:</strong> {other_count:,}</p>
        <p><small>Обновлено: {datetime.now().strftime("%Y-%m-%d %H:%M")}</small></p>
        </div>
        """

        self.map.get_root().html.add_child(folium.Element(stats_html))

    def _create_popup_text(self, row: pd.Series) -> str:
        """
        Создать текст для всплывающей подсказки.

        Args:
            row: Строка данных

        Returns:
            HTML текст для popup
        """
        age_days = row["median_age_days"]
        count = row["count"]

        # Преобразуем возраст в более читаемый формат
        if age_days < 30:
            age_str = f"{age_days:.0f} дней"
        elif age_days < 365:
            age_str = f"{age_days/30:.1f} месяцев"
        else:
            age_str = f"{age_days/365:.1f} лет"

        html = f"""
        <div style="font-family: Arial, sans-serif;">
            <h4>Ячейка #{row['cell_id']}</h4>
            <p><strong>Объектов:</strong> {count}</p>
            <p><strong>Медианный возраст:</strong> {age_str}</p>
            <p><strong>Средний возраст:</strong> {row['mean_age_days']:.0f} дней</p>
            <hr>
            <p><strong>По категориям:</strong></p>
            <ul>
                <li>Здания: {row['buildings_count']}</li>
                <li>Дороги: {row['roads_count']}</li>
                <li>POI: {row['poi_count']}</li>
                <li>Прочее: {row['other_count']}</li>
            </ul>
        </div>
        """

        return html

    def _get_age_color(self, age_days: float) -> str:
        """
        Получить цвет для возраста данных.

        Args:
            age_days: Возраст в днях

        Returns:
            Hex код цвета
        """
        if age_days <= 180:  # 0-6 месяцев
            return "#00FF00"  # Зелёный
        elif age_days <= 540:  # 6-18 месяцев
            return "#FFFF00"  # Жёлтый
        elif age_days <= 1080:  # 18-36 месяцев
            return "#FFA500"  # Оранжевый
        else:  # >36 месяцев
            return "#FF0000"  # Красный

    def add_layer_control(self) -> None:
        """Добавить контроль слоёв."""
        if self.map is None:
            return

        folium.LayerControl().add_to(self.map)

    def save_map(self, filename: str = "geofreshness_map.html") -> str:
        """
        Сохранить карту в HTML файл.

        Args:
            filename: Имя файла

        Returns:
            Путь к сохранённому файлу
        """
        if self.map is None:
            raise ValueError("Карта не создана")

        filepath = f"data/{filename}"
        self.map.save(filepath)

        print(f"Карта сохранена в {filepath}")
        return filepath

    def create_complete_map(
        self, grid_data: pd.DataFrame, title: str = "Карта свежести данных OpenStreetMap"
    ) -> folium.Map:
        """
        Создать полную карту со всеми элементами.

        Args:
            grid_data: DataFrame с данными сетки
            title: Заголовок карты

        Returns:
            Готовая карта
        """
        # Создаём базовую карту
        self.create_base_map()

        # Добавляем заголовок
        title_html = f"""
        <h3 align="center" style="font-size:20px; margin-top:0;">
            <b>{title}</b>
        </h3>
        """
        self.map.get_root().html.add_child(folium.Element(title_html))

        # Добавляем тепловую карту
        self.add_grid_heatmap(grid_data)

        # Добавляем слои по категориям
        self.add_category_layers(grid_data)

        # Добавляем легенду и статистику
        self.add_legend()
        self.add_statistics_panel(grid_data)

        # Добавляем контроль слоёв
        self.add_layer_control()

        return self.map


def create_simple_heatmap(
    grid_data: pd.DataFrame, center_coords: Tuple[float, float], output_file: str = "simple_heatmap.html"
) -> str:
    """
    Создать простую тепловую карту без дополнительных элементов.

    Args:
        grid_data: DataFrame с данными сетки
        center_coords: Координаты центра карты
        output_file: Имя выходного файла

    Returns:
        Путь к созданному файлу
    """
    # Подготавливаем данные для тепловой карты
    heat_data = []

    for _, row in grid_data.iterrows():
        if row["count"] > 0 and not pd.isna(row["median_age_days"]):
            # Используем возраст как "интенсивность" тепловой карты
            # Чем старше данные, тем выше интенсивность
            intensity = min(1.0, row["median_age_days"] / 1000)  # Нормализуем
            heat_data.append([row["center_lat"], row["center_lon"], intensity])

    # Создаём карту
    m = folium.Map(location=center_coords, zoom_start=12)

    # Добавляем тепловую карту
    plugins.HeatMap(heat_data, radius=15, blur=10, max_zoom=1).add_to(m)

    # Сохраняем
    import os

    os.makedirs("data", exist_ok=True)
    filepath = f"data/{output_file}"
    m.save(filepath)

    return filepath
