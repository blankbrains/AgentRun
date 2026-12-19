def enqueue_task(item, bucket=[]):
    """Append item to bucket and return the bucket."""
    bucket.append(item)
    return bucket
