################################################################################
#
# ar9311-scaler
#
################################################################################

AR9311_SCALER_VERSION = 1
AR9311_SCALER_SITE = $(BR2_EXTERNAL_FPVOS_PATH)/package/ar9311-scaler/src
AR9311_SCALER_SITE_METHOD = local
AR9311_SCALER_LICENSE = GPL-2.0-only
AR9311_SCALER_MODULE_SUBDIRS = .

$(eval $(kernel-module))
$(eval $(generic-package))
