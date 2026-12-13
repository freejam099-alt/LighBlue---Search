from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class ImageResult:
    title: str
    image_url: str
    thumbnail_url: str = ""
    source_url: str = ""  # page that hosts the image
    width: int = 0
    height: int = 0
    ext: str = ""  # png / jpg / gif / svg / webp ...
    engine: str = ""
    position: int = 0
    license: str = ""
    creator: str = ""
    engines: List[str] = field(default_factory=list)
    verified: str = "unchecked"  # ok | blocked | unchecked (dead links are dropped)
    score: float = 0.0
    similarity: Optional[float] = None

    def to_dict(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if v not in ("", None, 0, [])}
        d["engines"] = self.engines or [self.engine]
        return d
