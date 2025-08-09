"""
Главный модуль приложения geofreshness-map.
Точка входа для анализа свежести данных OpenStreetMap.
"""

import argparse
import os
import sys
from datetime import datetime
from typing import List, Optional, Tuple

# Добавляем путь к модулям
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from fetch_data import OverpassAPI, load_data_from_file, save_data_to_file
from process_data import DataProcessor
from visualize import MapVisualizer, create_simple_heatmap


def parse_arguments():
    """Парсинг аргументов командной строки."""
    parser = argparse.ArgumentParser(
        description="Анализ свежести данных OpenStreetMap",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Примеры использования:
  python main.py --city "Минск" --types buildings roads poi
  python main.py --coords 53.9 27.5 --radius 5 --grid-size 1000
  python main.py --city "Москва" --output moscow_freshness.html
        """,
    )

    # Группа для выбора области
    location_group = parser.add_mutually_exclusive_group(required=True)
    location_group.add_argument("--city", type=str, help="Название города для анализа")
    location_group.add_argument(
        "--coords", nargs=2, type=float, metavar=("LAT", "LON"), help="Координаты центра области (широта долгота)"
    )

    # Параметры области
    parser.add_argument("--radius", type=float, default=3.0, help="Радиус области в километрах (по умолчанию: 3.0)")

    # Параметры сетки
    parser.add_argument("--grid-size", type=int, default=500, help="Размер ячейки сетки в метрах (по умолчанию: 500)")

    # Типы объектов
    parser.add_argument(
        "--types",
        nargs="+",
        choices=["buildings", "roads", "poi"],
        default=["buildings", "roads", "poi"],
        help="Типы объектов для анализа (по умолчанию: все)",
    )

    # Выходной файл
    parser.add_argument(
        "--output",
        type=str,
        default="geofreshness_map.html",
        help="Имя выходного HTML файла (по умолчанию: geofreshness_map.html)",
    )

    # Режимы работы
    parser.add_argument("--load-cache", type=str, help="Загрузить данные из кэш-файла вместо запроса к API")

    parser.add_argument("--save-cache", type=str, help="Сохранить загруженные данные в кэш-файл")

    parser.add_argument(
        "--simple", action="store_true", help="Создать простую тепловую карту без дополнительных элементов"
    )

    parser.add_argument("--verbose", action="store_true", help="Подробный вывод")

    return parser.parse_args()


def get_bbox_and_center(args) -> Tuple[Tuple[float, float, float, float], Tuple[float, float]]:
    """
    Получить bounding box и центр области на основе аргументов.

    Args:
        args: Аргументы командной строки

    Returns:
        Tuple с bbox и координатами центра
    """
    api = OverpassAPI()

    if args.city:
        print(f"Поиск координат города: {args.city}")
        bbox = api.get_city_bbox(args.city)
        if not bbox:
            raise ValueError(f"Не удалось найти город: {args.city}")

        # Вычисляем центр
        south, west, north, east = bbox
        center = ((south + north) / 2, (west + east) / 2)

        print(f"Найден город: {args.city}")
        print(f"Bounding box: {bbox}")
        print(f"Центр: {center}")

    else:
        # Используем координаты и радиус
        lat, lon = args.coords
        center = (lat, lon)
        bbox = api.create_bbox_from_center(lat, lon, args.radius)

        print(f"Область вокруг координат: {lat}, {lon}")
        print(f"Радиус: {args.radius} км")
        print(f"Bounding box: {bbox}")

    return bbox, center


def main():
    """Главная функция приложения."""
    args = parse_arguments()

    if args.verbose:
        print("=== Анализ свежести данных OpenStreetMap ===")
        print(f"Запуск: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"Типы объектов: {', '.join(args.types)}")
        print(f"Размер сетки: {args.grid_size}м")

    try:
        # Получаем область анализа
        bbox, center = get_bbox_and_center(args)

        # Проверяем размер области и предупреждаем о возможных проблемах
        south, west, north, east = bbox
        area_km2 = ((north - south) * 111) * ((east - west) * 111 * abs(center[0] * 3.14159 / 180))
        estimated_cells = int(area_km2 * 1000000 / (args.grid_size * args.grid_size))
        
        if area_km2 > 100:  # Больше 100 км²
            print(f"⚠️  ПРЕДУПРЕЖДЕНИЕ: Большая область ({area_km2:.1f} км²)")
            print(f"   Ожидается ~{estimated_cells:,} ячеек сетки")
            print(f"   Это может занять много времени и памяти!")
            
        if estimated_cells > 5000:
            print(f"⚠️  КРИТИЧЕСКОЕ ПРЕДУПРЕЖДЕНИЕ: Слишком много ячеек ({estimated_cells:,})")
            print(f"   Рекомендуется увеличить размер сетки до {int((area_km2 * 1000000 / 1000) ** 0.5)}м или уменьшить область")

        # Загружаем или получаем данные
        if args.load_cache:
            print(f"Загрузка данных из кэша: {args.load_cache}")
            osm_data = load_data_from_file(args.load_cache)
            if not osm_data:
                print("Ошибка загрузки кэша, выполняем запрос к API")
                api = OverpassAPI()
                osm_data = api.fetch_data(bbox, args.types)
        else:
            print("Загрузка данных из Overpass API...")
            api = OverpassAPI()
            osm_data = api.fetch_data(bbox, args.types)

            # Сохраняем в кэш если указано
            if args.save_cache:
                save_data_to_file(osm_data, args.save_cache)

        if not osm_data or not osm_data.get("elements"):
            print("Не получено данных для анализа")
            return 1

        element_count = len(osm_data['elements'])
        print(f"Загружено {element_count:,} элементов")
        
        # Предупреждение о большом количестве элементов
        if element_count > 50000:
            print(f"⚠️  Большое количество элементов ({element_count:,})")
            print("   Обработка может занять несколько минут...")

        # Обрабатываем данные
        print("Обработка данных...")
        processor = DataProcessor(grid_size_m=args.grid_size)
        processor.load_osm_data(osm_data)

        # Создаём сетку
        print("Создание сетки...")
        processor.create_grid(bbox)

        # Распределяем объекты по сетке
        print("Распределение объектов по сетке...")
        processor.assign_objects_to_grid()

        # Рассчитываем статистику
        print("Расчёт статистики...")
        processor.calculate_grid_statistics()

        # Экспортируем данные
        grid_stats = processor.export_statistics()

        if args.verbose:
            print(f"Создано ячеек сетки: {len(grid_stats)}")
            print(f"Ячеек с данными: {len(grid_stats[grid_stats['count'] > 0])}")
            print(f"Всего объектов: {grid_stats['count'].sum()}")

        # Создаём карту
        print("Создание карты...")

        if args.simple:
            # Простая тепловая карта
            output_path = create_simple_heatmap(grid_stats, center, args.output)
        else:
            # Полная интерактивная карта
            visualizer = MapVisualizer(center)
            visualizer.create_complete_map(grid_stats)
            output_path = visualizer.save_map(args.output)

        print(f"Карта сохранена: {output_path}")
        print("Анализ завершён успешно!")

        # Выводим краткую статистику
        if args.verbose:
            print("\n=== Статистика ===")
            valid_cells = grid_stats[grid_stats["count"] > 0]
            if len(valid_cells) > 0:
                avg_age = valid_cells["median_age_days"].mean()
                print(f"Средний возраст данных: {avg_age:.0f} дней ({avg_age/365:.1f} лет)")

                # Распределение по возрастным группам
                fresh = len(valid_cells[valid_cells["median_age_days"] <= 180])
                moderate = len(
                    valid_cells[(valid_cells["median_age_days"] > 180) & (valid_cells["median_age_days"] <= 540)]
                )
                aging = len(
                    valid_cells[(valid_cells["median_age_days"] > 540) & (valid_cells["median_age_days"] <= 1080)]
                )
                old = len(valid_cells[valid_cells["median_age_days"] > 1080])

                print(f"Свежие данные (0-6 мес): {fresh} ячеек")
                print(f"Умеренно свежие (6-18 мес): {moderate} ячеек")
                print(f"Устаревающие (18-36 мес): {aging} ячеек")
                print(f"Устаревшие (>36 мес): {old} ячеек")

        return 0

    except KeyboardInterrupt:
        print("\nПрервано пользователем")
        return 1
    except Exception as e:
        print(f"Ошибка: {e}")
        if args.verbose:
            import traceback

            traceback.print_exc()
        return 1


if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)
