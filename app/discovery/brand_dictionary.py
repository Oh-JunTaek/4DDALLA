"""Seed brand vocabulary for local candidate exploration.

The entries are editorial identifiers, not verified rights or ownership facts.
No external site was consulted while assembling this initial list; every entry
therefore remains explicitly unverified until an operator supplies evidence.
"""

from __future__ import annotations

from .brand_candidates import BrandDictionaryEntry

VERIFICATION_STATUS = "UNVERIFIED"
VERIFICATION_NOTE = "Initial local vocabulary; official brand status not verified."


def _entry(
    brand_name: str,
    aliases: tuple[str, ...],
    service_categories: tuple[str, ...],
) -> BrandDictionaryEntry:
    return BrandDictionaryEntry(
        brand_name=brand_name,
        aliases=aliases,
        service_categories=service_categories,
        verification_status=VERIFICATION_STATUS,
        verification_note=VERIFICATION_NOTE,
    )


INITIAL_BRAND_DICTIONARY: tuple[BrandDictionaryEntry, ...] = (
    # Coffee
    _entry("스타벅스", ("Starbucks", "스타벅스 코리아"), ("카페",)),
    _entry("투썸플레이스", ("A TWOSOME PLACE", "Atwosome"), ("카페",)),
    _entry("이디야커피", ("EDIYA COFFEE", "이디야"), ("카페",)),
    _entry("메가커피", ("MEGA MGC COFFEE", "메가커피"), ("카페",)),
    _entry("컴포즈커피", ("COMPOSE COFFEE", "컴포즈"), ("카페",)),
    _entry("빽다방", ("Paik's Coffee",), ("카페",)),
    _entry("할리스커피", ("HOLLYS COFFEE", "Hollys"), ("카페",)),
    _entry("커피빈", ("Coffee Bean", "The Coffee Bean & Tea Leaf"), ("카페",)),
    _entry("폴바셋", ("Paul Bassett",), ("카페",)),
    _entry("파스쿠찌", ("PASCUCCI", "Pascucci"), ("카페",)),
    _entry("엔제리너스", ("Angel-in-us", "Angelinus"), ("카페",)),
    _entry("탐앤탐스", ("Tom N Toms", "TomNTomz"), ("카페",)),
    _entry("카페베네", ("CAFFE BENE", "Caffe Bene"), ("카페",)),
    _entry("공차", ("GONG CHA", "Gong Cha"), ("카페",)),
    _entry("요거프레소", ("YOGER PRESSO", "Yoger Presso"), ("카페",)),
    _entry("달콤커피", ("DAL.KOMM", "Dal.komm"), ("카페",)),
    # Bakery
    _entry("파리바게뜨", ("PARIS BAGUETTE", "Paris Baguette"), ("베이커리",)),
    _entry("뚜레쥬르", ("TOUS LES JOURS", "Tous Les Jours"), ("베이커리",)),
    _entry("던킨", ("DUNKIN'", "Dunkin Donuts"), ("베이커리",)),
    # Restaurants
    _entry("맥도날드", ("MCDONALD'S", "McDonald's"), ("음식점",)),
    _entry("버거킹", ("BURGER KING", "Burger King"), ("음식점",)),
    _entry("롯데리아", ("LOTTERIA",), ("음식점",)),
    _entry("맘스터치", ("MOM'S TOUCH", "Mom's Touch"), ("음식점",)),
    _entry("KFC", ("KENTUCKY FRIED CHICKEN", "Kentucky Fried Chicken"), ("음식점",)),
    _entry("서브웨이", ("SUBWAY",), ("음식점",)),
    _entry("피자헛", ("PIZZA HUT", "Pizza Hut"), ("음식점",)),
    _entry("도미노피자", ("DOMINO'S PIZZA", "Domino's Pizza"), ("음식점",)),
    _entry("파파존스", ("PAPA JOHN'S", "Papa John's"), ("음식점",)),
    _entry("미스터피자", ("MR. PIZZA", "Mr. Pizza"), ("음식점",)),
    _entry("BBQ 치킨", ("BBQ CHICKEN", "BBQ Chicken"), ("음식점",)),
    _entry("교촌치킨", ("KYOCHON CHICKEN", "Kyochon Chicken"), ("음식점",)),
)
