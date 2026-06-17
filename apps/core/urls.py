from django.urls import path
from .views import (
    home_landing,
    NostrIngestWebhookView,
    DriverMarketplaceFeedView,
    MarketplaceEventStreamView,
    RiderBidSelectionView,
    RideLifecycleTransitionView,
    DevLocalPurgeTriggerView,
)

urlpatterns = [
    path('api/nostr/ingest/', NostrIngestWebhookView.as_view(), name='nostr_ingest'),
    path('api/marketplace/', DriverMarketplaceFeedView.as_view(), name='driver_marketplace'),
    path('api/marketplace/stream/', MarketplaceEventStreamView.as_view(), name='market_stream'),
    path('api/request/<str:event_id>/bids/', RiderBidSelectionView.as_view(), name='bid_selection'),
    path('api/request/<str:event_id>/accept/', RiderBidSelectionView.as_view(), name='bid_accept'),
    path('api/session/<str:event_id>/step/', RideLifecycleTransitionView.as_view(), name='lifecycle_step'),
    path('api/dev/purge/', DevLocalPurgeTriggerView.as_view(), name='dev_purge'),
    path('', home_landing, name='home'),
]
