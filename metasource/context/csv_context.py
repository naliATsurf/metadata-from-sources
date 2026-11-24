"""
CSV ExecutionContext Implementation.

Reads any table of delimited text: a ``.csv``, a ``.tsv``, or a ``.txt`` file of
delimited columns. The delimiter is found in the file
(:func:`~metasource.context.delimited_text.delimiter_of`), and so is the encoding: a
table that is not UTF-8 is read in the encoding it is in, as a document is.
"""
import os
import pandas as pd
from typing import List, Dict, Any, Optional, Union
from pathlib import Path

from metasource.context.delimited_text import (
    SAMPLE_BYTES,
    decode,
    delimiter_of,
    file_encoding,
)
from metasource.context.base_context import (
    ContextType,
    FieldInfo,
    TabularContext,
    TabularResourceInfo,
)


class CSVContext(TabularContext):
    """
    ExecutionContext implementation for CSV files.
    """
    
    LARGE_FILE_THRESHOLD = 50 * 1024 * 1024
    DEFAULT_CHUNK_SIZE = 10000
    
    def __init__(
        self,
        source: Union[str, List[str], Dict[str, str]],
        name: str = "csv_context",
        description: Optional[str] = None,
        delimiter: Optional[str] = None,
        encoding: str = "utf-8",
        **read_options
    ):
        super().__init__(name=name, description=description)
        
        self._resources: Dict[str, str] = self._normalize_source(source)
        self._delimiter = delimiter
        self._encoding = encoding
        self._read_options = read_options
        self._delimiter_cache: Dict[str, str] = {}
        # The encoding each file is read in: ``encoding``, unless it is not in it.
        self._encoding_cache: Dict[str, str] = {}

    def _normalize_source(
        self, 
        source: Union[str, List[str], Dict[str, str]]
    ) -> Dict[str, str]:
        """Convert various input formats to dict of resource_name -> path."""
        if isinstance(source, str):
            resource_name = Path(source).stem
            return {resource_name: os.path.abspath(source)}
        
        elif isinstance(source, list):
            return {
                Path(p).stem: os.path.abspath(p)
                for p in source
            }
        
        elif isinstance(source, dict):
            return {
                name: os.path.abspath(path)
                for name, path in source.items()
            }
        
        else:
            raise ValueError(f"Invalid source type: {type(source)}")
    
    def _detect_delimiter(self, file_path: str) -> str:
        """Auto-detect the delimiter used in a CSV file."""
        if file_path in self._delimiter_cache:
            return self._delimiter_cache[file_path]
        
        if self._delimiter:
            self._delimiter_cache[file_path] = self._delimiter
            return self._delimiter
        
        try:
            with open(file_path, 'rb') as f:
                raw = f.read(SAMPLE_BYTES + 1)
            sample, _ = decode(raw[:SAMPLE_BYTES], self._encoding)
            if len(raw) > SAMPLE_BYTES:
                sample = sample.rsplit('\n', 1)[0]    # the sample cut its last line short
            delimiter = delimiter_of(sample, fewest_lines=1) or ','
        except OSError:
            delimiter = ','
        self._delimiter_cache[file_path] = delimiter
        return delimiter

    def _detect_encoding(self, file_path: str) -> str:
        """The encoding the file is read in: ``encoding``, unless it is not in it
        (:func:`~metasource.context.delimited_text.decode`)."""
        if file_path not in self._encoding_cache:
            try:
                self._encoding_cache[file_path] = file_encoding(file_path, self._encoding)
            except OSError:
                self._encoding_cache[file_path] = self._encoding
        return self._encoding_cache[file_path]

    def _get_read_kwargs(self, resource: str) -> Dict[str, Any]:
        """Get kwargs for pandas read_csv."""
        file_path = self._resources[resource]
        delimiter = self._detect_delimiter(file_path)

        kwargs = {
            'delimiter': delimiter,
            'encoding': self._detect_encoding(file_path),
            **self._read_options
        }
        return kwargs
    
    def _is_large_file(self, file_path: str) -> bool:
        """Check if file exceeds the large file threshold."""
        try:
            return os.path.getsize(file_path) > self.LARGE_FILE_THRESHOLD
        except OSError:
            return False
    
    @property
    def context_type(self) -> ContextType:
        if len(self._resources) > 1:
            return ContextType.MULTI_CSV
        return ContextType.SINGLE_CSV
    
    @property
    def resources(self) -> List[str]:
        return list(self._resources.keys())
    
    def _load_resource_info(self, resource: str) -> TabularResourceInfo:
        """Load metadata for a CSV file."""
        file_path = self._resources[resource]
        kwargs = self._get_read_kwargs(resource)
        
        file_size = os.path.getsize(file_path) if os.path.exists(file_path) else None
        
        sample_df = pd.read_csv(file_path, nrows=100, **kwargs)
        
        if self._is_large_file(file_path):
            item_count = sum(
                len(chunk) 
                for chunk in pd.read_csv(
                    file_path, 
                    chunksize=self.DEFAULT_CHUNK_SIZE,
                    usecols=[0],
                    **kwargs
                )
            )
        else:
            item_count = len(pd.read_csv(file_path, usecols=[0], **kwargs))
        
        fields = []
        for col in sample_df.columns:
            col_data = sample_df[col]
            fields.append(FieldInfo(
                name=col,
                dtype=str(col_data.dtype),
                nullable=col_data.isnull().any(),
                sample_values=col_data.dropna().head(5).tolist()
            ))
        
        return TabularResourceInfo(
            name=resource,
            item_count=item_count,
            fields=fields,
            location=file_path,
            size_in_bytes=file_size
        )
    
    def read_resource(
        self, 
        resource: str, 
        fields: Optional[List[str]] = None,
        limit: Optional[int] = None,
        **kwargs
    ) -> pd.DataFrame:
        """Read a CSV file into a DataFrame."""
        if resource not in self._resources:
            raise ValueError(f"Resource '{resource}' not found. Available: {self.resources}")
        
        file_path = self._resources[resource]
        read_kwargs = {**self._get_read_kwargs(resource), **kwargs}
        
        if fields:
            read_kwargs['usecols'] = fields
        if limit:
            read_kwargs['nrows'] = limit
        
        return pd.read_csv(file_path, **read_kwargs)

    def get_delimiter(self, resource: str) -> str:
        file_path = self._resources[resource]
        return self._detect_delimiter(file_path)
